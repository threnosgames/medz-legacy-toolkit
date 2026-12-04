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
"""SOURCE LAB — kaynak zekâsı.

Bir dosya için: format/metadata, LUFS-I, LRA, True Peak, sample peak, clipping,
spektral rolloff, PLR/DR, FLAC bütünlüğü ve kayıplı/kayıpsız sınıflandırma.
Kaynak dosyalar salt okunur; tüm geçici veriler proje .tmp dizinine yazılır.
"""
from __future__ import annotations

import csv
import json
import re
import struct
from pathlib import Path

import numpy as np

from . import config
from .audioio import decode_float, file_info, raw_to_file, run


# ------------------------------------------------------------------- FFmpeg ölçüm
def _ffmpeg_filter(args_after_af: list[str], raw: Path | str, fmt: str, sr: int,
                   ch: int, extra: list[str] | None = None) -> str:
    args = [config.FFMPEG, "-v", "info", "-f", fmt, "-ar", str(sr), "-ac", str(ch),
            "-i", str(raw)]
    if extra:
        args += extra
    args += ["-af", ",".join(args_after_af), "-f", "null", "-"]
    rc, _, err = run(args)
    return err if rc == 0 else err


def lufs_lra(raw: Path | str, fmt: str, sr: int, ch: int) -> tuple[float | None, float | None]:
    """ITU-R BS.1770 entegre loudness ve LRA (ffmpeg ebur128)."""
    err = _ffmpeg_filter(["ebur128=framelog=quiet"], raw, fmt, sr, ch)
    i = re.search(r"Input Integrated:\s*(-?\d+\.?\d*)", err)
    lra = re.search(r"Input LRA:\s*(-?\d+\.?\d*)", err)
    if i is None:      # eski/sürüm farklılığı
        i = re.search(r"I:\s*(-?\d+\.?\d*)\s*LUFS", err)
    if lra is None:
        lra = re.search(r"LRA:\s*(-?\d+\.?\d*)\s*LU", err)
    return (float(i.group(1)) if i else None, float(lra.group(1)) if lra else None)


def true_peak(raw: Path | str, fmt: str, sr: int, ch: int) -> tuple[float | None, int]:
    """True Peak: SoXR ile 4× oversampling + astats tepe ölçümü (ara örnek tepe yaklaşımı).

    out_sample_fmt=dbl ZORUNLU: FFmpeg aksi halde astats için zinciri s16'ya indirip
    float 0 dBFS üzerinde kırpıyor (ölçülen tepe yanlış 0 dB olurdu). Kanıt: verbose log
    'fmt:dbl r:44100Hz -> fmt:s16 r:176400Hz'. Aynı resampler kitaplığı kullanılır.
    """
    target = int(sr) * 4
    err = _ffmpeg_filter([f"aresample={target}:resampler=soxr:precision=28:out_sample_fmt=dbl",
                          "astats=metadata=0:reset=0"], raw, fmt, sr, ch)
    peaks = re.findall(r"Peak level[: ]+dB[:\s]*(-?\d+\.?\d*)", err)
    tp = float(peaks[-1]) if peaks else None
    nsamp = re.findall(r"Number of samples[: ]+([\d]+)", err)
    n = int(nsamp[-1]) if nsamp else 0
    return tp, n


# ------------------------------------------------------------------- numpy ölçüm
def peak_stats(arr: np.ndarray) -> dict:
    """Sample peak, clipping sayısı ve ardışık clipping çalışmaları."""
    a = np.abs(np.asarray(arr, dtype=np.float64))
    if a.size == 0:
        return {"peak_db": None, "clipped_samples": 0, "clipped_runs": 0,
                "rms_db": None, "dr_db": None}
    peak = float(a.max())
    rms = float(np.sqrt(np.mean(np.asarray(arr, dtype=np.float64) ** 2)))
    clip = a >= 0.9995
    per_sample = clip.any(axis=1) if clip.ndim > 1 else clip
    clipped = int(clip.sum())
    # ardışık clipping çalışmaları (en az 3 örnek) — kırpılma kanıtı
    runs = 0
    if per_sample.any():
        d = np.diff(per_sample.astype(np.int8))
        runs = int((d == 1).sum())
        if per_sample[0]:
            runs += 1
    long_runs = 0
    if per_sample.any():
        idx = np.flatnonzero(per_sample)
        groups = np.split(idx, np.flatnonzero(np.diff(idx) != 1))
        long_runs = int(sum(1 for g in groups if len(g) >= 3))
    return {
        "peak_db": config.lin2db(peak) if peak > 0 else None,
        "peak_linear": peak,
        "clipped_samples": clipped,
        "clipped_run_groups": runs,
        "clipped_long_runs": long_runs,
        "rms_db": config.lin2db(rms) if rms > 0 else None,
        "dr_db": (config.lin2db(peak / rms) if rms > 0 else None),
    }


def spectrum_metrics(arr: np.ndarray, sr: int) -> dict:
    """Welch ortalamalı spektrum: yüksek frekans enerjisi ve rolloff noktası."""
    from scipy.signal import welch

    x = np.asarray(arr, dtype=np.float64).mean(axis=1) if arr.ndim > 1 else np.asarray(arr, dtype=np.float64)
    nperseg = min(8192, max(256, len(x)))
    f, psd = welch(x, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)
    with np.errstate(divide="ignore"):
        db = 10.0 * np.log10(np.maximum(psd, 1e-20))

    nyq = sr / 2.0
    band = lambda lo, hi: db[(f >= lo) & (f < min(hi, nyq))]
    ref = band(1000, 4000)
    ref_db = float(np.median(ref)) if ref.size else None
    hf = band(16000, 20000)
    hf_db = float(np.mean(hf)) if hf.size else None

    rolloff = None
    if ref_db is not None:
        thresh = ref_db - 30.0
        above = f[db > thresh]
        rolloff = float(above.max()) if above.size else None

    return {
        "hf_16_20k_db": hf_db,
        "ref_1_4k_db": ref_db,
        "hf_vs_ref_db": (hf_db - ref_db) if (hf_db is not None and ref_db is not None) else None,
        "rolloff_hz": rolloff,
        "nyquist_hz": nyq,
    }


# ------------------------------------------------------------------- FLAC bütünlük
def flac_md5_check(path: str | Path) -> dict:
    """STREAMINFO içindeki MD5'i decode edilmiş PCM ile karşılaştırır."""
    p = Path(path)
    data = p.read_bytes()[:4096]
    if not data.startswith(b"fLaC"):
        return {"status": "YOK", "reason": "fLaC başlığı yok"}
    off = 4
    md5 = None
    bits = None
    sr = None
    while off + 4 <= len(data):
        blk = data[off] & 0x7F
        ln = int.from_bytes(data[off + 1:off + 4], "big")
        body = data[off + 4:off + 4 + ln]
        if blk == 0:
            if len(body) >= 34:
                packed = int.from_bytes(body[10:18], "big")
                sr = packed >> 44
                nch = ((packed >> 41) & 0x7) + 1
                bits = ((packed >> 36) & 0x1F) + 1
                md5 = body[18:34].hex()
            break
        if data[off] & 0x80:
            break
        off += 4 + ln
    if md5 is None:
        return {"status": "YOK", "reason": "STREAMINFO MD5 bulunamadı"}

    fmt = "s16le" if bits <= 16 else ("s24le" if bits <= 24 else "s32le")
    try:
        from .audioio import decode

        arr, used_sr, ch = decode(p, fmt=fmt)
    except Exception as exc:
        return {"status": "DECODE HATASI", "reason": str(exc)[:200]}
    if fmt == "s24le":
        # decode() s24 için normalize edilmiş float döner → 24-bit ham paket yeniden kurulur
        v = np.clip(np.round(arr * 8388608.0), -8388608, 8388607).astype(np.int32) & 0xFFFFFF
        raw = v.astype(np.uint8).reshape(-1, 3).tobytes()
    else:
        # s16le / s32le: decode() ham tamsayı döner; olduğu gibi hash'lenir
        raw = np.ascontiguousarray(arr).tobytes()

    got = config_md5(raw)
    return {
        "status": "PASS" if got == md5 else "FAIL",
        "streaminfo_md5": md5,
        "decoded_md5": got,
        "bits": bits, "sample_rate": sr, "channels": nch, "decoded_sr": used_sr,
    }


def config_md5(data: bytes) -> str:
    import hashlib

    return hashlib.md5(data).hexdigest()


# ------------------------------------------------------------------- metadata
def metadata(path: str | Path) -> dict:
    """Mutagen ile etiket + kapak varlığı (dosya salt okunur okunur)."""
    import mutagen
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4

    tags: dict[str, str] = {}
    cover = False
    cover_bytes: bytes | None = None
    try:
        m = mutagen.File(str(path))
    except Exception as exc:
        return {"tags": {}, "cover": False, "error": str(exc)[:200]}
    if m is None:
        return {"tags": {}, "cover": False, "error": "etiket okunamadı"}

    if isinstance(m, MP4):
        for k, v in (m.tags or {}).items():
            if k == "covr":
                cover = True
                if v:
                    cover_bytes = bytes(v[0])
                continue
            if k in ("trkn", "disk"):
                first = v[0] if isinstance(v, list) and v else v
                if isinstance(first, (tuple, list)) and first:
                    n = first[0]
                    tot = first[1] if len(first) > 1 else 0
                    tags[k] = f"{n}/{tot}" if tot else str(n)
                elif isinstance(first, int):
                    tags[k] = str(first)
                continue
            if isinstance(v, list) and v and isinstance(v[0], str):
                tags[k] = v[0]
            elif isinstance(v, int):
                tags[k] = str(v)
    elif isinstance(m, ID3):
        pics = m.tags.getall("APIC") if m.tags else []
        if pics:
            cover = True
            cover_bytes = pics[0].data
        for k, v in (m.tags or {}).items():
            if str(k).startswith("T"):
                tags[str(k)] = str(v)
    else:
        for k, v in m.items():
            try:
                if isinstance(v, list) and v and isinstance(v[0], (str, bytes)):
                    txt = v[0]
                    if isinstance(txt, bytes):
                        continue
                    tags[str(k)] = txt
            except Exception:
                continue

    return {"tags": tags, "cover": bool(cover), "cover_bytes": cover_bytes}


# ------------------------------------------------------------------- sınıflandırma
def classify(info: dict, an: dict, integrity: dict | None, decoded_ok: bool = False) -> dict:
    codec = (info.get("codec") or "").lower()
    reasons: list[str] = []

    if codec in config.LOSSY_CODECS:
        klass = "KAYIPLI KAYNAK"
        reasons.append(f"kodlayıcı {config.LOSSY_CODECS[codec]} — kayıplı sıkıştırma")
        if an.get("hf_vs_ref_db") is not None and an["hf_vs_ref_db"] < -12:
            reasons.append("yüksek frekans enerjisi 1-4 kHz referansının 12 dB altında")
        return {"class": klass, "reasons": reasons, "lossless": False}

    if codec in config.LOSSLESS_CODECS:
        if integrity and integrity.get("status") == "PASS":
            klass = "KAYIPSIZ / DECODE PASS"
            reasons.append("FLAC STREAMINFO MD5 decode ile birebir eşleşti")
        elif integrity and integrity.get("status") == "FAIL":
            klass = "BOZUK FLAC"
            reasons.append("STREAMINFO MD5 ile decode MD5 uyuşmuyor")
        elif codec == "flac":
            klass = "KAYNAĞI DOĞRULANMADI"
            reasons.append("FLAC MD5 okunamadı")
        elif decoded_ok:
            klass = "KAYIPSIZ / DECODE PASS"
            reasons.append(
                f"{config.LOSSLESS_CODECS[codec]} decode hatasız; gömülü bütünlük sahası yok "
                "(MD5/parite yok) → format kayıpsız, içerik kökeni ayrıca doğrulanmalı"
            )
        else:
            klass = "KAYNAĞI DOĞRULANMADI (kayıpsız format)"
            reasons.append("decode yapılmadı")

        hf = an.get("hf_vs_ref_db")
        roll = an.get("rolloff_hz")
        nyq = an.get("nyquist_hz") or 0
        if hf is not None and hf < -12 and nyq >= 20000:
            reasons.append(
                f"spektral işaret: 16-20 kHz bandı referansın {hf:.1f} dB altında, "
                f"rolloff ~{int(roll) if roll else '?'} Hz — kayıplı kaynak şüphesi"
            )
            if klass.startswith("KAYIPSIZ"):
                klass = "ŞÜPHELİ KAYNAK"
        elif roll is not None and roll < 16000:
            reasons.append(
                f"rolloff ~{int(roll)} Hz — düşük olabilir, tek başına kanıt değildir "
                "(kaynak master'ı veya düşük örnekleme hızı olabilir)"
            )
        return {"class": klass, "reasons": reasons, "lossless": True}

    return {"class": "DOĞRULANMADI", "reasons": [f"tanınmayan kodlayıcı '{codec}'"], "lossless": False}


# ------------------------------------------------------------------- dosya analizi
AUDIO_EXT = {".flac", ".alac", ".wav", ".aiff", ".aif", ".aifc", ".mp3", ".aac",
             ".m4a", ".m4b", ".ogg", ".oga", ".opus", ".wma", ".ape", ".wv"}


def analyze(path: str | Path, deep: bool = True, keep_tmp: bool = False) -> dict:
    info = file_info(path)
    row = {**info, "analysis": {}, "integrity": None, "class": None, "reasons": []}
    if info.get("error"):
        row["class"] = "OKUNAMADI"
        row["reasons"] = [info["error"]]
        return row

    meta = metadata(path)
    row["meta_tags"] = meta.get("tags")
    row["has_cover"] = meta.get("cover")

    if not deep:
        row["class"] = classify(info, {}, None, decoded_ok=False)["class"]
        return row

    free = config.free_ram_mib()
    if free is not None and free < config.RAM_MIN_FREE_MIB:
        row["class"] = "ATLANDI (RAM)"
        row["reasons"] = [f"serbest RAM {free} MiB < {config.RAM_MIN_FREE_MIB} MiB"]
        return row

    try:
        arr, sr, ch = decode_float(path)
    except Exception as exc:
        row["class"] = "DECODE HATASI"
        row["reasons"] = [str(exc)[:300]]
        return row

    row["decoded_sr"] = sr
    row["decoded_ch"] = ch
    row["analysis"] = peak_stats(arr)
    row["analysis"].update(spectrum_metrics(arr, sr))

    tmp = config.TMP / (Path(path).stem + f".{sr}hz.an.f32.raw")
    config.TMP.mkdir(parents=True, exist_ok=True)
    try:
        raw_to_file(arr.astype(np.float32), tmp, "f32le")
        li, lra = lufs_lra(tmp, "f32le", sr, ch)
        tp, _ = true_peak(tmp, "f32le", sr, ch)
        row["analysis"]["lufs_i"] = li
        row["analysis"]["lra"] = lra
        row["analysis"]["true_peak_db"] = tp
        if li is not None and row["analysis"].get("peak_db") is not None:
            row["analysis"]["plr_db"] = row["analysis"]["peak_db"] - li
    finally:
        if not keep_tmp:
            try:
                tmp.unlink()
            except OSError:
                pass

    if (info.get("codec") or "").lower() == "flac":
        row["integrity"] = flac_md5_check(path)

    cl = classify(info, row["analysis"], row["integrity"])
    row["class"] = cl["class"]
    row["reasons"] = cl["reasons"]
    return row


# ------------------------------------------------------------------- tarama
def collect_files(root: str | Path, recursive: bool = True) -> list[Path]:
    root = Path(root)
    if root.is_file():
        return [root]
    out: list[Path] = []
    it = root.rglob("*") if recursive else root.glob("*")
    for p in it:
        if p.is_file() and p.suffix.lower() in AUDIO_EXT:
            out.append(p)
    return sorted(out)


def _norm_key(row: dict) -> str:
    t = row.get("meta_tags") or {}
    album = (t.get("album") or t.get("ALBUM") or "").casefold().strip()
    artist = (t.get("artist") or t.get("ARTIST") or "").casefold().strip()
    title = (t.get("title") or t.get("TITLE") or row["name"]).casefold().strip()
    return f"{artist}|{album}|{title}"


def scan(root: str | Path, deep: bool = True, limit: int | None = None) -> list[dict]:
    files = collect_files(root)
    rows = []
    for n, f in enumerate(files):
        if limit and n >= limit:
            break
        rows.append(analyze(f, deep=deep))
    return rows


def write_report(rows: list[dict], name: str) -> dict:
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    j = config.REPORTS / f"{name}.json"
    j.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    c = config.REPORTS / f"{name}.csv"
    cols = ["path", "codec", "sample_rate", "bit_depth", "channels", "duration",
            "bitrate", "size", "lufs_i", "lra", "true_peak_db", "peak_db",
            "clipped_samples", "dr_db", "hf_vs_ref_db", "rolloff_hz",
            "has_cover", "class"]
    with open(c, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in rows:
            a = r.get("analysis") or {}
            w.writerow([r.get("path"), r.get("codec"), r.get("sample_rate"),
                        r.get("bit_depth"), r.get("channels"), r.get("duration"),
                        r.get("bitrate"), r.get("size"), a.get("lufs_i"), a.get("lra"),
                        a.get("true_peak_db"), a.get("peak_db"),
                        a.get("clipped_samples"), a.get("dr_db"),
                        a.get("hf_vs_ref_db"), a.get("rolloff_hz"),
                        r.get("has_cover"), r.get("class")])

    summary = {
        "files": len(rows),
        "classes": {},
        "lossy": sum(1 for r in rows if not r.get("class", "").startswith("KAYIPSIZ")),
        "with_cover": sum(1 for r in rows if r.get("has_cover")),
    }
    for r in rows:
        summary["classes"][r.get("class") or "?"] = summary["classes"].get(r.get("class") or "?", 0) + 1
    sj = config.REPORTS / f"{name}_ozet.json"
    sj.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"json": str(j), "csv": str(c), "summary": str(sj), "rows": len(rows)}


def compare_masters(rows: list[dict]) -> list[dict]:
    """Aynı albüm/şarkının farklı master sürümlerini yan yana getirir."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("error"):
            continue
        groups.setdefault(_norm_key(r), []).append(r)
    out = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        out.append({
            "key": key,
            "variants": [
                {
                    "path": i.get("path"), "codec": i.get("codec"),
                    "sr": i.get("sample_rate"), "bits": i.get("bit_depth"),
                    "dur": i.get("duration"), "size": i.get("size"),
                    "lufs_i": (i.get("analysis") or {}).get("lufs_i"),
                    "true_peak_db": (i.get("analysis") or {}).get("true_peak_db"),
                    "hf_vs_ref_db": (i.get("analysis") or {}).get("hf_vs_ref_db"),
                    "class": i.get("class"),
                }
                for i in items
            ],
        })
    return out
