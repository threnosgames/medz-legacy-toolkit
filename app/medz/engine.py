# SPDX-License-Identifier: GPL-3.0-or-later
# This file is part of MEDZ Legacy Toolkit.
# Copyright (C) 2026 Threnos Games
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# See the LICENSE file for the full license text.
"""DSP ENGINE — dört dinleme profili ve sıralı dönüştürme kuyruğu.

İşlem zinciri (her dosya için sıralı, tek işçi):
  1 decode (+ gerekiyorsa SoXR resampling, float64 çıkış)
  2 sabit headroom kazanç azaltımı (gerekirse)
  3 TEK kalibrasyon filtresi: PEQ veya FIR (asla ikisi birden)
  4 isteğe bağlı crossfeed (yalnız SOUNDSTAGE)
  5 True Peak ölçümü (SoXR 4× oversampling + astats)
  6 gerekiyorsa sabit gain azaltımı (limiter/kompresör yok)
  7 yalnız bit derinliği azalırken TPDF dither
  8 ALAC kodlama (16-bit giriş birebir taşınır)
  9 çıktı decode + teknik doğrulama + metadata kopyalama

Kayıplı kaynaklar varsayılan olarak olduğu gibi bırakılır; DSP kopyası istenirse
üretilebilir ama "lossless" iddiası taşımaz.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import analysis, config, eq
from .audioio import decode_float, encode_raw, encode_source_copy, file_info, raw_to_file, run

SCALE = 32768.0


# ------------------------------------------------------------------- profil tanımı
@dataclass
class EngineOptions:
    profile: str = "pure"                 # pure | reference | precision | soundstage
    target_sr: int = config.TARGET_SR
    bitdepth: int = config.TARGET_BIT
    peq_profile: str = "autoeq_m40x_peq"
    fir_profile: str = "autoeq_m40x_fir_44100"
    crossfeed: float = 0.35
    soundstage_base: str = "peq"          # soundstage temel kalibrasyonu: peq | fir
    tp_limit_db: float = config.TP_LIMIT_DB
    headroom_db: float = 0.0              # elle eklenen emniyet payı (0 = otomatik)
    process_lossy: bool = False           # kayıplı kaynaklara DSP uygulanmasın (default)
    keep_source_format: bool = True       # kayıplı kaynak → ATLANDI, formatı korunur
    album_gain: bool = True               # aynı albümde ortak gain kullan
    copy_metadata: bool = True
    overwrite: bool = False

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


PROFILE_LABELS = {
    "pure": "PURE — orijinal master (EQ/crossfeed/dinamik işlem yok)",
    "reference": "REFERENCE — AutoEq oratory1990 ölçüm PEQ",
    "precision": "PRECISION — AutoEq minimum-phase FIR convolution",
    "soundstage": "SOUNDSTAGE — kalibrasyon + isteğe bağlı hafif crossfeed",
}


# ------------------------------------------------------------------- yardımcılar
def _tpdf_dither(arr: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Triangular PDF dither: iki bağımsız uniform toplamı, 1 LSB genlik."""
    a = np.asarray(arr, dtype=np.float64) * SCALE
    noise = rng.random(a.shape) - rng.random(a.shape)   # [-1, 1] aralığı → ±1 LSB
    return a + noise


def _quantize(arr: np.ndarray, dither: bool, rng: np.random.Generator) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    if dither:
        v = _tpdf_dither(a, rng)
    else:
        v = a * SCALE
    return np.clip(np.round(v), -32768, 32767).astype(np.int16)


def _verify_bit_exact(src: str | Path, dst: str | Path) -> tuple[bool, str]:
    """Kaynak ve çıktı PCM'ini s16 olarak karşılaştırır (bit-perfect kanıtı)."""
    import hashlib

    from .audioio import decode

    a, sr_a, ch_a = decode(src, "s16le")
    b, sr_b, ch_b = decode(dst, "s16le")
    if sr_a != sr_b or ch_a != ch_b:
        return False, f"biçim uyuşmuyor: {sr_a} Hz/{ch_a} ch vs {sr_b} Hz/{ch_b} ch"
    ha = hashlib.md5(np.ascontiguousarray(a).tobytes()).hexdigest()
    hb = hashlib.md5(np.ascontiguousarray(b).tobytes()).hexdigest()
    if ha == hb:
        return True, f"PCM birebir eşleşme ({a.shape[0]} örnek, {sr_a} Hz, {ch_a} ch, md5 {ha[:12]})"
    n = min(a.shape[0], b.shape[0])
    first = int(np.argmax(a[:n] != b[:n])) if not np.array_equal(a[:n], b[:n]) else -1
    return False, (f"PCM farkı: kaynak md5 {ha[:12]} çıktı md5 {hb[:12]}, "
                   f"ilk fark örnek {first}, uzunluk {a.shape[0]}/{b.shape[0]}")


def _tp_from_raw(path: Path | str, fmt: str, sr: int, ch: int) -> float | None:
    """Ham float dosyasının True Peak değeri (SoXR 4× oversampling + astats, dbl zincir)."""
    args = [config.FFMPEG, "-v", "info", "-f", fmt, "-ar", str(sr), "-ac", str(ch),
            "-i", str(path), "-af",
            f"aresample={sr*4}:resampler=soxr:precision=28:out_sample_fmt=dbl,astats=metadata=0:reset=0",
            "-f", "null", "-"]
    rc, _, err = run(args)
    peaks = re.findall(r"Peak level[: ]+dB[:\s]*(-?\d+\.?\d*)", err) if rc == 0 else []
    return float(peaks[-1]) if peaks else None


def _lufs_from_raw(path: Path | str, fmt: str, sr: int, ch: int) -> tuple[float | None, float | None]:
    args = [config.FFMPEG, "-v", "info", "-f", fmt, "-ar", str(sr), "-ac", str(ch),
            "-i", str(path), "-af", "ebur128=framelog=quiet", "-f", "null", "-"]
    rc, _, err = run(args)
    if rc != 0:
        return None, None
    i = re.search(r"Input Integrated:\s*(-?\d+\.?\d*)", err)
    lra = re.search(r"Input LRA:\s*(-?\d+\.?\d*)", err)
    return (float(i.group(1)) if i else None, float(lra.group(1)) if lra else None)


def true_peak_file(path: str | Path) -> float | None:
    """Kaynak dosyanın True Peak değeri (DSP'siz, geçici ham dosya gerektirmez)."""
    sr = int(file_info(path).get("sample_rate") or config.TARGET_SR)
    args = [config.FFMPEG, "-v", "info", "-i", str(path), "-map", "0:a", "-vn",
            "-af",
            f"aresample={sr*4}:resampler=soxr:precision=28:out_sample_fmt=dbl,astats=metadata=0:reset=0",
            "-f", "null", "-"]
    rc, _, err = run(args)
    peaks = re.findall(r"Peak level[: ]+dB[:\s]*(-?\d+\.?\d*)", err) if rc == 0 else []
    return float(peaks[-1]) if peaks else None


def _album_key(info: dict, tags: dict) -> str:
    album = (tags.get("album") or tags.get("©alb") or "").strip().casefold()
    artist = (tags.get("artist") or tags.get("©ART") or tags.get("albumartist") or "").strip().casefold()
    if album:
        return f"{artist}|{album}"
    return str(Path(info["path"]).parent)


# ------------------------------------------------------------------- metadata
def copy_metadata(src: str | Path, dst: str | Path) -> dict:
    """Kaynak etiket + albüm kapağını ALAC/M4A çıktısına taşır (UTF-8 Türkçe güvenli)."""
    import mutagen
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4, MP4Cover

    src_m = mutagen.File(str(src))
    if src_m is None:
        return {"copied": {}, "cover": False}

    def get(tag, keys):
        for k in keys:
            try:
                v = tag.get(k)
            except Exception:
                continue
            if isinstance(v, list) and v:
                v = v[0]
            if isinstance(v, bytes):
                continue
            if v is not None and str(v).strip():
                return str(v)
        return None

    cover_bytes = None
    cover_fmt = MP4Cover.FORMAT_JPEG
    if isinstance(src_m, MP4):
        covr = (src_m.tags or {}).get("covr") if hasattr(src_m, "tags") else None
        if covr:
            cover_bytes = bytes(covr[0])
            cover_fmt = getattr(covr[0], "imageformat", MP4Cover.FORMAT_JPEG)
    elif isinstance(src_m, ID3):
        pics = src_m.tags.getall("APIC") if src_m.tags else []
        if pics:
            cover_bytes = pics[0].data
            cover_fmt = MP4Cover.FORMAT_PNG if pics[0].mime.lower().endswith("png") else MP4Cover.FORMAT_JPEG
    else:
        pics = getattr(src_m, "pictures", None)
        if pics:
            cover_bytes = bytes(pics[0].data)

    vals = {
        "©nam": get(src_m, ("title", "©nam", "TIT2")),
        "©ART": get(src_m, ("artist", "©ART", "TPE1")),
        "aART": get(src_m, ("albumartist", "album_artist", "TPE2")),
        "©alb": get(src_m, ("album", "©alb", "TALB")),
        "©day": get(src_m, ("date", "year", "©day", "TDRC")),
        "©gen": get(src_m, ("genre", "©gen", "TCON")),
        "©cmt": get(src_m, ("comment", "©cmt", "COMM")),
        "trkn": get(src_m, ("track", "trkn", "TRCK")),
        "disk": get(src_m, ("disc", "disk", "TPOS")),
    }

    out = MP4(str(dst))
    if out.tags is None:
        out.add_tags()
    copied = {}
    for k, v in vals.items():
        if v is None:
            continue
        if k in ("trkn", "disk"):
            digits = re.sub(r"\D", " ", v).split()
            try:
                n = int(digits[0])
            except (IndexError, ValueError):
                continue
            total = int(digits[1]) if len(digits) > 1 else 0
            out.tags[k] = [(n, total)]
        else:
            out.tags[k] = [v]
        copied[k] = vals[k]
    if cover_bytes:
        out.tags["covr"] = [MP4Cover(cover_bytes, imageformat=cover_fmt)]
    out.save()
    return {"copied": copied, "cover": bool(cover_bytes)}


# ------------------------------------------------------------------- tek dosya
def convert_one(src: str | Path, dst_dir: str | Path, opts: EngineOptions,
                gain_override_db: float | None = None,
                cancel: threading.Event | None = None) -> dict:
    """Tek dosyayı seçili profile göre ALAC'a dönüştürür ve doğrular."""
    t0 = time.time()
    src = Path(src)
    dst_dir = Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    out_path = dst_dir / (src.stem + ".m4a")

    res: dict = {
        "src": str(src), "dst": str(out_path), "profile": opts.profile,
        "profile_label": PROFILE_LABELS.get(opts.profile, opts.profile),
        "status": "BAŞLADI", "notes": [], "warnings": [],
        "precision": "float64 (numpy)", "resampler": "SoXR precision=28 (tek resampler)",
        "dither": None, "bit_exact_to_source": None, "gain_db": 0.0,
    }

    if cancel is not None and cancel.is_set():
        res["status"] = "İPTAL"
        return res

    info = file_info(src)
    if info.get("error"):
        res["status"] = "HATA"
        res["notes"].append(info["error"])
        return res
    res.update({"in_codec": info.get("codec"), "in_sr": info.get("sample_rate"),
                "in_bits": info.get("bit_depth"), "in_ch": info.get("channels"),
                "in_duration": info.get("duration"), "in_size": info.get("size")})

    cl = analysis.classify(info, {}, None, decoded_ok=False)
    res["in_class"] = cl["class"]
    res["is_lossy"] = not cl["lossless"]

    # ---- kayıplı kaynak politikası
    if res["is_lossy"] and opts.keep_source_format and opts.profile == "pure":
        res["status"] = "ATLANDI (kayıplı kaynak)"
        res["notes"].append("kayıplı kaynak varsayılan olarak olduğu gibi bırakılır; "
                            "DSP kopyası için process_lossy açılmalı")
        return res
    if res["is_lossy"]:
        res["warnings"].append(
            "KAYIPLI KAYNAK: ALAC'a dönüştürmek kayıpsızlık üretmez; yalnız konteyner/örnekleme değişimi"
        )

    # ---- PURE bit-perfect hızlı yolu
    pure = opts.profile == "pure"
    if pure and cl["lossless"] and info.get("sample_rate") == opts.target_sr \
            and (info.get("bit_depth") or 16) == opts.bitdepth and info.get("channels", 2) <= 2 \
            and opts.headroom_db == 0.0:
        rc, err = encode_source_copy(src, out_path)
        if rc != 0:
            res["status"] = "HATA"
            res["notes"].append(err[:300])
            return res
        ok, msg = _verify_bit_exact(src, out_path)
        res["bit_exact_to_source"] = ok
        res["precision"] = "bit-perfect remux (dönüştürme yok)"
        res["dither"] = "yok (bit-perfect)"
        res["notes"].append(msg)
        res["status"] = "PASS (bit-perfect)" if ok else "FAIL (bit-perfect uyuşmadı)"
        if opts.copy_metadata:
            try:
                res["metadata"] = copy_metadata(src, out_path)
            except Exception as exc:
                res["warnings"].append(f"metadata: {exc}")
        res["elapsed_s"] = round(time.time() - t0, 2)
        return res

    # ---- 1 decode (+ resample)
    need_resample = info.get("sample_rate") != opts.target_sr
    try:
        arr, sr, ch = decode_float(src, target_sr=opts.target_sr if need_resample else None)
    except Exception as exc:
        res["status"] = "HATA"
        res["notes"].append(f"decode: {exc}")
        return res
    res["work_sr"] = sr
    res["work_ch"] = ch
    res["resampled"] = bool(need_resample)
    if need_resample:
        res["notes"].append(f"örnekleme hızı {info['sample_rate']} → {opts.target_sr} Hz (SoXR precision 28, FFmpeg dbl zinciri)")
        res["bit_exact_to_source"] = False

    if cancel is not None and cancel.is_set():
        res["status"] = "İPTAL"
        return res

    # ---- 2/3 kalibrasyon filtresi (tek) + headroom
    chain_gain_db = 0.0
    if opts.profile == "reference":
        prof = eq.get_profile(opts.peq_profile)
        if prof is None or not prof.enabled:
            res["status"] = "HATA"
            res["notes"].append(f"PEQ profili yok/devre dışı: {opts.peq_profile}")
            return res
        if not prof.verified:
            res["warnings"].append("profil DOĞRULANMADI — kullanıcı onayıyla açıldı")
        arr = eq.apply_peq(arr, prof.filters, sr)
        chain_gain_db = eq.max_chain_gain_db(prof.filters, sr) + prof.preamp_db
        res["filter"] = {"kind": "PEQ", "id": prof.id, "source": prof.source,
                         "preamp_db": prof.preamp_db, "filters": [f.label for f in prof.filters],
                         "max_chain_gain_db": round(chain_gain_db, 2)}
    elif opts.profile == "precision":
        prof = eq.get_profile(opts.fir_profile)
        if prof is None or not prof.enabled or not prof.ir_path:
            res["status"] = "HATA"
            res["notes"].append(f"FIR profili yok/devre dışı: {opts.fir_profile}")
            return res
        ir = eq.load_ir(prof.ir_path)
        if int(ir["sample_rate"]) != int(sr):
            res["warnings"].append(
                f"IR örnekleme hızı {ir['sample_rate']} ≠ çalışma hızı {sr}; IR yeniden örneklendi")
            from scipy.signal import resample_poly
            g = _gcd_safe(sr, int(ir["sample_rate"]))
            ir["data"] = resample_poly(ir["data"], sr // g, int(ir["sample_rate"]) // g, axis=0)
        gain = eq.fir_gain_correction_db(ir) + prof.ir_gain_db
        arr = eq.apply_fir(arr, ir, gain)
        chain_gain_db = gain
        res["filter"] = {"kind": "FIR", "id": prof.id, "ir_path": ir["path"],
                         "ir_samples": ir["samples"], "ir_channels": ir["channels"],
                         "peak_response_db": round(ir["peak_response_db"], 2),
                         "gain_applied_db": round(gain, 2),
                         "delay_samples": ir["delay_samples"]}
    elif opts.profile == "soundstage":
        pid = opts.fir_profile if opts.soundstage_base == "fir" else opts.peq_profile
        prof = eq.get_profile(pid)
        if prof is None or not prof.enabled:
            res["status"] = "HATA"
            res["notes"].append(f"SOUNDSTAGE kalibrasyon profili yok/devre dışı: {pid}")
            return res
        if prof.kind == "fir" and prof.ir_path:
            ir = eq.load_ir(prof.ir_path)
            gain = eq.fir_gain_correction_db(ir) + prof.ir_gain_db
            arr = eq.apply_fir(arr, ir, gain)
            chain_gain_db = gain
            filter_info = {"kind": "FIR+crossfeed", "id": prof.id,
                           "ir_samples": ir["samples"], "gain_applied_db": round(gain, 2)}
        else:
            arr = eq.apply_peq(arr, prof.filters, sr)
            chain_gain_db = eq.max_chain_gain_db(prof.filters, sr) + prof.preamp_db
            filter_info = {"kind": "PEQ+crossfeed", "id": prof.id, "preamp_db": prof.preamp_db}
        before = eq.mono_compatibility(arr)
        arr = eq.apply_crossfeed(arr, sr, mix=opts.crossfeed)
        after = eq.mono_compatibility(arr)
        filter_info.update({
            "crossfeed_mix": opts.crossfeed, "crossfeed_cutoff_hz": 700,
            "crossfeed_hp_hz": 150,
            "corr_before": round(before["correlation"], 3),
            "corr_after": round(after["correlation"], 3),
            "mono_peak_before": round(before.get("mono_peak", 0.0), 4),
            "mono_peak_after": round(after.get("mono_peak", 0.0), 4),
        })
        res["filter"] = filter_info
        res["warnings"].append("SOUNDSTAGE bir tercih profilidir; PURE/REFERENCE'tan objektif üstün değildir")

    # ---- 5 True Peak
    tmp_f64 = config.TMP / (src.stem + f".dsp.{sr}.f64.raw")
    config.TMP.mkdir(parents=True, exist_ok=True)
    raw_to_file(arr, tmp_f64, "f64le")
    try:
        tp = _tp_from_raw(tmp_f64, "f64le", sr, ch)
    finally:
        try:
            tmp_f64.unlink()
        except OSError:
            pass
    res["tp_before_gain"] = tp

    # ---- 6 sabit gain azaltımı (album-common olabilir)
    #   0.05 dB emniyet payı: 16-bit nicelleme + TPDF dither ölçümü ±0.01 dB kaydırabiliyor,
    #   sınırın tam üstüne (-1.000 dBTP) çıkmamak için.
    margin = 0.05
    need = 0.0
    if tp is not None:
        need = max(0.0, tp - (opts.tp_limit_db - margin))
    if opts.headroom_db > 0:
        need = max(need, opts.headroom_db)
    gain_db = -(gain_override_db if gain_override_db is not None else need)
    if gain_db < 0:
        arr = arr * config.db2lin(gain_db)
    res["gain_db"] = round(gain_db, 3)
    res["album_gain_used"] = gain_override_db is not None

    # ---- 7 dither kararı
    in_bits = info.get("bit_depth") or 16
    processed = opts.profile != "pure"
    needs_bitdepth_reduction = opts.bitdepth < in_bits
    dither = bool(processed or res["resampled"] or needs_bitdepth_reduction)
    res["dither"] = "TPDF" if dither else "yok"
    if opts.profile == "pure" and not res["resampled"] and not needs_bitdepth_reduction:
        res["dither"] = "yok (işlenmemiş, uyumlu kaynak)"

    rng = np.random.default_rng(20261203)
    s16 = _quantize(arr, dither, rng)

    # ---- 8 ALAC kodlama
    tmp_s16 = config.TMP / (src.stem + f".out.{sr}.s16.raw")
    raw_to_file(s16, tmp_s16, "s16le")
    try:
        rc, err = encode_raw(tmp_s16, out_path, "s16le", sr, ch)
    finally:
        try:
            tmp_s16.unlink()
        except OSError:
            pass
    if rc != 0:
        res["status"] = "HATA"
        res["notes"].append(f"encode: {err[:400]}")
        return res

    # ---- 9 doğrulama
    try:
        out_info = file_info(out_path)
        res["out_codec"] = out_info.get("codec")
        res["out_sr"] = out_info.get("sample_rate")
        res["out_bits"] = out_info.get("bit_depth")
        res["out_ch"] = out_info.get("channels")
        res["out_size"] = out_info.get("size")
        out_tp = true_peak_file(out_path)
        res["out_true_peak_db"] = out_tp
        res["out_clipped"] = False
        if out_tp is not None and out_tp > 0.0:
            res["out_clipped"] = True
            res["status"] = "FAIL (True Peak > 0 dBFS)"
            return res
        if opts.copy_metadata:
            res["metadata"] = copy_metadata(src, out_path)
    except Exception as exc:
        res["warnings"].append(f"doğrulama: {exc}")

    res["status"] = "PASS"
    res["elapsed_s"] = round(time.time() - t0, 2)
    if opts.profile == "pure" and res["bit_exact_to_source"] is None:
        res["bit_exact_to_source"] = False
        res["notes"].append("yüksek çözünürlüklü/örneklenmiş kaynak → hedef 16/44.1: orijinal PCM ile bit-perfect DEĞİL")
    return res


def _gcd_safe(a: int, b: int) -> int:
    from math import gcd

    return gcd(int(a), int(b)) or 1


# ------------------------------------------------------------------- kuyruk
def required_gains(files: list[Path], opts: EngineOptions,
                   cancel: threading.Event | None = None) -> dict[str, float]:
    """Albüm başına gerekli ortak gain azaltımını hesaplar (dB, pozitif sayı)."""
    import mutagen

    groups: dict[str, list[float]] = {}
    for f in files:
        if cancel is not None and cancel.is_set():
            break
        tp = true_peak_file(f)
        if tp is None:
            continue
        try:
            m = mutagen.File(str(f))
            tags = dict(m.tags or {}) if m is not None else {}
        except Exception:
            tags = {}
        key = _album_key({"path": str(f)}, tags)
        groups.setdefault(key, []).append(max(0.0, tp - opts.tp_limit_db))
    return {k: max(v) for k, v in groups.items()}


def convert_batch(files: list[Path], dst_dir: str | Path, opts: EngineOptions,
                  progress_cb=None, cancel: threading.Event | None = None) -> list[dict]:
    """Sıralı kuyruk. Aynı albümdeki dosyalarda ortak gain kullanılır."""
    gains = required_gains(files, opts, cancel) if (opts.album_gain and opts.profile != "pure") else {}
    results: list[dict] = []
    import mutagen

    for i, f in enumerate(files):
        if cancel is not None and cancel.is_set():
            results.append({"src": str(f), "status": "İPTAL", "profile": opts.profile})
            break
        try:
            m = mutagen.File(str(f))
            tags = dict(m.tags or {}) if m is not None else {}
        except Exception:
            tags = {}
        key = _album_key({"path": str(f)}, tags)
        g = gains.get(key, 0.0) if gains else None
        r = convert_one(f, dst_dir, opts, gain_override_db=(g if g and g > 0 else None), cancel=cancel)
        results.append(r)
        if progress_cb:
            progress_cb(i + 1, len(files), r)
    return results


def write_job_report(results: list[dict], name: str) -> str:
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    p = config.REPORTS / f"{name}.json"
    p.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(p)
