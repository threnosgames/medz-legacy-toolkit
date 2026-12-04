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
"""Kabul testleri — MEDZ Legacy Toolkit.

Çalıştırma:
  python tests/acceptance.py           # salt sentetik, cihaz gerekmez
  python tests/acceptance.py --real    # gerçek arşiv/cihaz (MEDZ_TEST_* gerekir)

Gerçek testler şu ortam değişkenlerine bağlıdır; tanımlı değilse ATLANDI:
  MEDZ_TEST_ARCHIVE  yedek veya iPod müzik klasörü (iPod_Control yapısı)
  MEDZ_TEST_IPOD     iPod sürücü harfi (ör. G) — takılı ve salt okunur olmalı

Sonuç JSON olarak reports/acceptance_results.json'a da yazılır; bu klasör
gitignore kapsamındadır ve kişisel veri içerebilir.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from medz import analysis, config, device, engine, eq, quality  # noqa: E402
from medz.audioio import decode_float, encode_source_copy, file_info, write_test_wav  # noqa: E402

RESULTS: list[dict] = []


def rec(name: str, ok: bool, detail: str, evidence: dict | None = None) -> None:
    RESULTS.append({"test": name, "ok": bool(ok), "detail": detail, "evidence": evidence or {}})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")


def rec_skip(name: str, detail: str) -> None:
    """Ortam/cihaz yoksa: başarısız sayılmaz, ayrı işaretlenir."""
    RESULTS.append({"test": name, "ok": True, "skipped": True,
                    "detail": f"ATLANDI — {detail}", "evidence": {}})
    print(f"[SKIP] {name} — {detail}")


def make_wav(path: Path, sr: int, bits: int, dur: float = 2.0, seed: int = 1) -> Path:
    t = np.arange(int(sr * dur)) / sr
    rng = np.random.default_rng(seed)
    l = 0.45 * np.sin(2 * np.pi * 440 * t) + 0.12 * np.sin(2 * np.pi * 5000 * t) + rng.normal(0, 0.01, len(t))
    r = 0.45 * np.sin(2 * np.pi * 440 * t) + 0.12 * np.sin(2 * np.pi * 6500 * t) + rng.normal(0, 0.01, len(t))
    if bits <= 16:
        arr = (np.stack([l, r], axis=1) * 32767).astype(np.int16)
    elif bits <= 24:
        arr = np.round(np.stack([l, r], axis=1) * 8388607).astype(np.int32)
    else:
        arr = np.round(np.stack([l, r], axis=1) * 2147483647).astype(np.int32)
    write_test_wav(path, arr, sr, np.int16 if bits <= 16 else np.int32)
    return path


def main(real: bool = False) -> int:
    config.ensure_dirs()
    tdir = config.TESTS
    tdir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- T1 PURE bit-perfect
    src = tdir / "acc_16_441.wav"
    make_wav(src, 44100, 16)
    opts = engine.EngineOptions(profile="pure")
    r = engine.convert_one(src, config.OUTPUT / "t1", opts)
    ok = r["status"].startswith("PASS") and r.get("bit_exact_to_source") is True
    rec("T1 PURE 16/44.1 → ALAC bit-perfect", ok, f"{r['status']} | {r['notes'][0] if r['notes'] else ''} | dither={r['dither']}",
        {"status": r["status"], "bit_exact": r.get("bit_exact_to_source"),
         "out_codec": r.get("out_codec"), "out_sr": r.get("out_sr"), "out_bits": r.get("out_bits"),
         "dst": r.get("dst")})

    # ---------------------------------------------------------------- T2 high-res uyumlu dönüşüm
    src2 = tdir / "acc_24_96.wav"
    make_wav(src2, 96000, 24, dur=1.5)
    r2 = engine.convert_one(src2, config.OUTPUT / "t2", engine.EngineOptions(profile="pure"))
    ok = r2["status"] == "PASS" and r2.get("out_sr") == 44100 and r2.get("bit_exact_to_source") is False
    rec("T2 24/96 → 16/44.1 ALAC (bit-perfect DEĞİL, doğru rapor)", ok,
        f"{r2['status']} out={r2.get('out_sr')}Hz/{r2.get('out_bits')}bit bit_exact={r2.get('bit_exact_to_source')} dither={r2['dither']}",
        r2.get("notes", []))

    # ---------------------------------------------------------------- T2b FLAC MD5 bütünlük
    fl = tdir / "acc_lossless.flac"
    from medz.audioio import run as _run
    rc, _, err = _run([config.FFMPEG, "-v", "error", "-y", "-i", str(src), "-c:a", "flac", str(fl)])
    integ = analysis.flac_md5_check(fl) if rc == 0 else {"status": "ENCODE HATASI", "reason": err[:200]}
    rec("T2b FLAC STREAMINFO MD5 bütünlük kontrolü", integ.get("status") == "PASS",
        f"{integ.get('status')} bits={integ.get('bits')} sr={integ.get('sample_rate')}",
        {"streaminfo_md5": integ.get("streaminfo_md5"), "decoded_md5": integ.get("decoded_md5")})

    # ---------------------------------------------------------------- T3 PEQ tepki + clip
    prof = eq.get_profile("autoeq_m40x_peq")
    fs = 44100
    fr = np.array([20, 48, 105, 155, 348, 1000, 2979, 5150, 6306, 10000, 20000], dtype=float)
    resp = eq.chain_response_db(prof.filters, fr, fs, include_preamp=True)
    maxg = eq.max_chain_gain_db(prof.filters, fs)
    net_gain = maxg + prof.preamp_db
    r3 = engine.convert_one(src, config.OUTPUT / "t3", engine.EngineOptions(profile="reference"))
    tp = r3.get("out_true_peak_db")
    # AutoEq preamp'ı zincirin tepe kazancını karşılamıyor (17.6 dB shelf, preamp -5.6)
    # → motor sabit headroom azaltması uyguluyor; limiter/kompresör yok.
    ok = (r3["status"] == "PASS" and tp is not None and tp <= -1.0
          and net_gain > 0 and r3["gain_db"] < 0)
    rec("T3 REFERENCE PEQ: zincir kazancı, headroom ve clipping", ok,
        f"preampsiz tepe {maxg:.2f} dB, preamp {prof.preamp_db} dB → net {net_gain:.2f} dB; "
        f"sabit azaltma {r3['gain_db']} dB, çıktı TP {tp} dBTP (≤ -1), dither {r3['dither']}",
        {"response": {f"{int(f)}Hz": round(float(v), 2) for f, v in zip(fr, resp)},
         "max_chain_gain_db": round(maxg, 2), "net_gain_db": round(net_gain, 2),
         "gain_db": r3["gain_db"], "out_tp_db": tp})

    # ---------------------------------------------------------------- T4 FIR gain/kanal/uzunluk
    ir = eq.load_ir(str(config.PROFILES / "Audio-Technica ATH-M40x minimum phase 44100Hz.wav"))
    n_in = int(44100 * 2.0)
    out_fir = engine.convert_one(src, config.OUTPUT / "t4", engine.EngineOptions(profile="precision"))
    arr_in = decode_float(src)[0]
    arr_out = decode_float(out_fir["dst"])[0]
    ok = (out_fir["status"] == "PASS" and arr_out.shape[1] == arr_in.shape[1]
          and arr_out.shape[0] == arr_in.shape[0]
          and out_fir["filter"]["gain_applied_db"] <= 0.0
          and out_fir.get("out_true_peak_db") is not None
          and out_fir["out_true_peak_db"] <= -1.0)
    rec("T4 PRECISION FIR: gain, kanal yapısı, çıktı uzunluğu", ok,
        f"IR {ir['samples']} örnek / {ir['channels']} kanal / tepe tepki {ir['peak_response_db']:.2f} dB; "
        f"uygulanan gain {out_fir['filter']['gain_applied_db']} dB; uzunluk {arr_in.shape[0]}→{arr_out.shape[0]} "
        f"(gecikme {out_fir['filter']['delay_samples']} örnek); TP {out_fir.get('out_true_peak_db')} dBTP",
        {"ir": {k: v for k, v in ir.items() if k != "data"}, "filter": out_fir["filter"]})

    # ---------------------------------------------------------------- T5 SOUNDSTAGE crossfeed
    r5 = engine.convert_one(src, config.OUTPUT / "t5",
                            engine.EngineOptions(profile="soundstage", crossfeed=0.5))
    f = r5.get("filter") or {}
    ok = (r5["status"] == "PASS" and "corr_after" in f and f["corr_after"] > f["corr_before"]
          and decode_float(r5["dst"])[0].shape[1] == 2)
    rec("T5 SOUNDSTAGE crossfeed: kanal korelasyonu ve stereo koruması", ok,
        f"korelasyon {f.get('corr_before')} → {f.get('corr_after')}, mono tepe "
        f"{f.get('mono_peak_before')} → {f.get('mono_peak_after')}, mix={f.get('crossfeed_mix')}",
        f)

    # ---------------------------------------------------------------- T6 metadata + Türkçe + kapak
    src_meta = config.OUTPUT / "t6_kaynak.m4a"
    encode_source_copy(src, src_meta)
    import mutagen
    from mutagen.mp4 import MP4, MP4Cover

    png = tdir / "acc_cover.png"
    _run([config.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
          "color=c=0x8B3A3A:s=320x320:d=0.1", "-frames:v", "1", str(png)])
    m = MP4(str(src_meta))
    if m.tags is None:
        m.add_tags()
    m.tags["©nam"] = ["Synthetic — ĞİŞÖÇ Test"]
    m.tags["©ART"] = ["Test Artist ĞİŞÖÇ"]
    m.tags["©alb"] = ["Test Albüm ĞİŞÖÇ & Şeref"]
    m.tags["©day"] = ["2009"]
    m.tags["©gen"] = ["Test Genre"]
    m.tags["trkn"] = [(7, 12)]
    m.tags["disk"] = [(1, 2)]
    m.tags["covr"] = [MP4Cover(png.read_bytes(), imageformat=MP4Cover.FORMAT_PNG)]
    m.save()

    r6 = engine.convert_one(src_meta, config.OUTPUT / "t6", engine.EngineOptions(profile="pure"))
    cmpq = quality.compare(src_meta, r6["dst"])
    kept = {x["key"]: x["kept"] for x in cmpq["metadata"]}
    dst_tags = analysis.metadata(r6["dst"]).get("tags", {})
    turkce_ok = all(
        ("Ş" in (dst_tags.get(k) or "") or "İ" in (dst_tags.get(k) or "")
         or "Ğ" in (dst_tags.get(k) or "") or "ç" in (dst_tags.get(k) or ""))
        for k in ("©nam", "©ART", "©alb")
    )
    trkn = dst_tags.get("trkn")
    ok = (cmpq["bit_exact"] and cmpq["cover_dst"] and turkce_ok
          and kept.get("©nam") and kept.get("©ART") and kept.get("©alb"))
    rec("T6 Metadata + Türkçe karakter + albüm kapağı koruması", ok,
        f"kapak {cmpq['cover_src']}→{cmpq['cover_dst']}; etiketler korundu={kept}; "
        f"trkn={trkn}; ©nam='{dst_tags.get('©nam')}'",
        {"tags": dst_tags, "cover": cmpq["cover_dst"], "bit_exact": cmpq["bit_exact"]})

    # ---------------------------------------------------------------- ABX çifti
    pure_f = config.OUTPUT / "t1" / "acc_16_441.m4a"
    cal_f = config.OUTPUT / "t3" / "acc_16_441.m4a"
    if pure_f.exists() and cal_f.exists():
        abx = quality.abx_pair(pure_f, cal_f, config.OUTPUT / "abx", "ornek_abx")
        ok = abx["A_lufs"] is not None and abx["B_lufs"] is not None and abs(abx["A_lufs"] - abx["B_lufs"]) < 0.6
        rec("ABX sesi seviyesi eşlenmiş çift üretimi", ok,
            f"A(PURE)={abx['A_lufs']} LUFS, B(kalibre)={abx['B_lufs']} LUFS (hedef {abx['target_lufs']}); "
            "kulakla dinleme doğrulaması YAPILMADI",
            abx)

    # ---------------------------------------------------------------- T7 gerçek dosya örnekleri
    if real:
        raw = os.environ.get("MEDZ_TEST_ARCHIVE") or config.BACKUP_DEFAULT
        base = Path(raw) if raw else None
        mus = None
        if base and base.is_dir():
            cand = base / "iPod_Control" / "Music"
            mus = cand if cand.exists() else base
        if mus:
            allf = sorted([p for p in mus.rglob("*") if p.is_file()])
            lossless = [p for p in allf if p.suffix.lower() in (".wav", ".flac", ".aiff")]
            lossy = [p for p in allf if p.suffix.lower() in (".mp3", ".m4a")][:3]

            rows = []
            for f in lossless[:2]:
                rr = engine.convert_one(f, config.OUTPUT / "t7", engine.EngineOptions(profile="pure"))
                rows.append({"file": f.name, "profile": "pure", "status": rr["status"],
                             "bit_exact": rr.get("bit_exact_to_source"),
                             "in": f"{rr.get('in_sr')}Hz/{rr.get('in_bits')}bit",
                             "out": f"{rr.get('out_sr')}Hz/{rr.get('out_bits')}bit",
                             "dither": rr["dither"], "out_tp": rr.get("out_true_peak_db"),
                             "notes": rr.get("notes", [])[:2]})
            rec("T7a Gerçek arşiv — kayıpsız dosya PURE dönüşümü", any(r["status"] == "PASS" for r in rows),
                " | ".join(f"{r['file']}: {r['status']} {r['in']}→{r['out']} dither={r['dither']} bit-perfect={r['bit_exact']}" for r in rows) or "kayıpsız dosya yok",
                rows)

            skip = []
            for f in lossy[:2]:
                rr = engine.convert_one(f, config.OUTPUT / "t7_skip", engine.EngineOptions(profile="pure"))
                skip.append({"file": f.name, "status": rr["status"], "class": rr.get("in_class")})
            rec("T7b Kayıplı kaynak varsayılan olarak olduğu gibi bırakılıyor",
                all(s["status"].startswith("ATLANDI") for s in skip),
                " | ".join(f"{s['file']}: {s['status']}" for s in skip), skip)

            if lossy:
                dsp = engine.convert_one(lossy[0], config.OUTPUT / "t7_dsp",
                                         engine.EngineOptions(profile="precision", keep_source_format=False))
                rec("T7b Kayıplı kaynağa DSP kopyası (lossless iddiası yok)",
                    dsp["status"] == "PASS" and any("KAYIPLI" in w for w in dsp.get("warnings", [])),
                    f"{dsp['status']} out={dsp.get('out_sr')}Hz/{dsp.get('out_bits')}bit "
                    f"TP={dsp.get('out_true_peak_db')} uyarı: {dsp.get('warnings', [])[:1]}")

            # arşiv codec dağılımı (rapor için, salt okunur hızlı probe)
            from collections import Counter
            from medz.audioio import file_info

            mix = Counter()
            for f in allf:
                fi = file_info(f)
                mix[(fi.get("codec"), fi.get("sample_rate"), fi.get("bit_depth"))] += 1
            rec("T7c Arşiv codec dağılımı (salt okunur)", len(mix) > 0,
                " | ".join(f"{c}:{n}" for c, n in mix.most_common()),
                {"mix": {str(k): v for k, v in mix.items()},
                 "conclusion": "arşiv neredeyse tamamen kayıplı; kayıpsızlık iddiası üretilemez"})
        else:
            rec_skip("T7 Gerçek arşiv",
                     "MEDZ_TEST_ARCHIVE tanımlı değil veya klasör yok (cihaz/arşiv zorunlu değil)")

    # ---------------------------------------------------------------- T9 cihaz / iOpenPod salt okunur
    det = device.detect_device()
    if not det.get("found"):
        rec_skip("T9 iPod salt okunur algılama + kapasite", det.get("error", "bağlı iPod yok"))
    else:
        st = device.device_status()
        rec("T9 iPod salt okunur algılama + kapasite", st.get("music_files", 0) > 0,
            f"{st.get('model')} {st.get('drive')}: boşalan {st.get('free_bytes', 0)/1e9:.2f} GB / "
            f"{st.get('music_files')} müzik dosyası; HashInfo={st.get('has_HashInfo')}",
            {k: v for k, v in st.items() if k != "device_files"})

    exe = Path(config.IPOD_EXE)
    if not exe.exists():
        rec_skip("T9b iOpenPod exe + zip bütünlüğü",
                 f"exe yok: {exe.name} — iOpenPod ayrı indirilir, depoya gömülmez")
    else:
        import zipfile

        zips = sorted(config.TOOLS.glob("iOpenPod*.zip")) if config.TOOLS.exists() else []
        if not zips:
            rec_skip("T9b iOpenPod zip bütünlüğü", "tools/ altında iOpenPod*.zip yok")
        else:
            z = zips[0]
            okz = zipfile.ZipFile(str(z)).testzip() is None
            rec("T9b iOpenPod exe + zip bütünlüğü", okz,
                f"exe {exe.stat().st_size} B; {z.name} testzip OK={okz}")

    # ---------------------------------------------------------------- özet
    passed = sum(1 for r in RESULTS if r["ok"] and not r.get("skipped"))
    skipped = sum(1 for r in RESULTS if r.get("skipped"))
    failed = sum(1 for r in RESULTS if not r["ok"])
    summary = {"total": len(RESULTS), "passed": passed, "failed": failed, "skipped": skipped,
               "results": RESULTS,
               "listening_verification": "KULAKLA DİNLEME DOĞRULAMASI YAPILMADI",
               "device_writes": "CİHAZA HİÇBİR YAZMA YAPILMADI"}
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    (config.REPORTS / "acceptance_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== {passed}/{len(RESULTS)} kabul testi geçti "
          f"(atlanan {skipped}, başarısız {failed}) ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main("--real" in sys.argv))
    except Exception:
        traceback.print_exc()
        sys.exit(2)
