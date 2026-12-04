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
"""MEDZ Legacy Toolkit — komut satırı girişi.

Örnekler:
  python -m medz.cli scan "C:/path/to/ipod/iPod_Control/Music" --deep --limit 50
  python -m medz.cli convert bir_dosya.flac --profile reference --out output/reference
  python -m medz.cli abx output/pure/x.m4a output/reference/x.m4a --out output/abx
  python -m medz.cli compare kaynak.flac cikt.m4a
  python -m medz.cli profiles
  python -m medz.cli device --status
  python -m medz.cli device --launch
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import analysis, config, device, engine, quality
from .eq import chain_response_db, get_profile, list_profiles, load_catalog


def cmd_scan(a: argparse.Namespace) -> int:
    rows = analysis.scan(a.path, deep=not a.quick, limit=a.limit)
    rep = analysis.write_report(rows, a.name)
    print(json.dumps(rep["summary"], ensure_ascii=False, indent=2))
    print(f"JSON: {rep['json']}\nCSV:  {rep['csv']}")
    return 0


def cmd_convert(a: argparse.Namespace) -> int:
    root = Path(a.path)
    files = analysis.collect_files(root)
    if not files:
        print("dönüştürülecek dosya bulunamadı")
        return 2
    opts = engine.EngineOptions(
        profile=a.profile, target_sr=a.sr, bitdepth=a.bits,
        peq_profile=a.peq, fir_profile=a.fir, crossfeed=a.crossfeed,
        soundstage_base=a.soundstage_base, tp_limit_db=a.tp,
        headroom_db=a.headroom, keep_source_format=not a.process_lossy,
        album_gain=not a.no_album_gain, copy_metadata=not a.no_metadata,
    )
    if not config.ram_ok()[0]:
        print(f"RAM kapısı: serbest {config.free_ram_mib()} MiB < {config.RAM_MIN_FREE_MIB} MiB — başlatılmadı")
        return 3
    print(f"{len(files)} dosya, profil={a.profile}, hedef={a.sr}Hz/{a.bits}bit → {a.out}")
    results = engine.convert_batch(files[: a.limit] if a.limit else files, Path(a.out), opts,
                                   progress_cb=lambda i, n, r: print(f"  [{i}/{n}] {r['src'].split(chr(92))[-1]}: {r['status']}"))
    report = engine.write_job_report(results, f"is_{a.profile}")
    ok = sum(1 for r in results if r["status"].startswith("PASS"))
    print(f"PASS {ok}/{len(results)}  rapor: {report}")
    return 0


def cmd_compare(a: argparse.Namespace) -> int:
    print(json.dumps(quality.compare(a.src, a.dst), ensure_ascii=False, indent=2))
    return 0


def cmd_abx(a: argparse.Namespace) -> int:
    man = quality.abx_pair(a.pure, a.cal, Path(a.out), name=a.name)
    print(json.dumps(man, ensure_ascii=False, indent=2))
    return 0


def cmd_profiles(a: argparse.Namespace) -> int:
    cat = load_catalog()
    for p in list_profiles():
        maxg = chain_response_db(p.filters, __import__("numpy").geomspace(20, 20000, 512), 44100, include_preamp=False).max() if p.filters else None
        print(f"- {p.id:26s} {p.kind:5s} doğrulanmış={p.verified} etkin={p.enabled} preamp={p.preamp_db}"
              + (f" tepe_kazanç={maxg:.1f}dB" if maxg is not None else ""))
        print(f"    kaynak: {p.source}")
        if p.notes:
            print(f"    not: {p.notes}")
    print("\nNOT: " + "; ".join(cat.get("notes", [])))
    return 0


def cmd_device(a: argparse.Namespace) -> int:
    if a.launch:
        print(json.dumps(device.launch_iopenpod(), ensure_ascii=False, indent=2))
        return 0
    if a.cleanup:
        print(json.dumps(device.cleanup_preview(a.drive, a.limit), ensure_ascii=False, indent=2))
        return 0
    st = device.device_status(a.drive)
    bk = device.backup_status(a.backup)
    prev = device.sync_preview(a.drive, a.prepared)
    print(json.dumps({"device": st, "backup": bk, "preview": prev}, ensure_ascii=False, indent=2))
    return 0


def cmd_config(a) -> int:
    """Yapılandırma ve FFmpeg durumu (kişisel değerleri yazdırmaz)."""
    if getattr(a, "init", False):
        path = config.write_default_config()
        print(f"config.json hazır: {path}")
    ok, msg = config.ffmpeg_status()
    print(json.dumps({"ffmpeg_ok": ok, "ffmpeg_message": msg, **config.config_summary()},
                     ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv=None) -> int:
    config.ensure_dirs()
    ap = argparse.ArgumentParser(prog="medz", description="MEDZ Legacy Toolkit CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan"); s.add_argument("path"); s.add_argument("--deep", action="store_true")
    s.add_argument("--quick", action="store_true"); s.add_argument("--limit", type=int, default=None)
    s.add_argument("--name", default="scan"); s.set_defaults(func=cmd_scan)

    c = sub.add_parser("convert"); c.add_argument("path")
    c.add_argument("--profile", default="pure", choices=list(engine.PROFILE_LABELS))
    c.add_argument("--out", default=str(config.OUTPUT))
    c.add_argument("--sr", type=int, default=config.TARGET_SR)
    c.add_argument("--bits", type=int, default=16)
    c.add_argument("--peq", default="autoeq_m40x_peq")
    c.add_argument("--fir", default="autoeq_m40x_fir_44100")
    c.add_argument("--crossfeed", type=float, default=0.35)
    c.add_argument("--soundstage-base", default="peq", choices=["peq", "fir"])
    c.add_argument("--tp", type=float, default=config.TP_LIMIT_DB)
    c.add_argument("--headroom", type=float, default=0.0)
    c.add_argument("--process-lossy", action="store_true")
    c.add_argument("--no-album-gain", action="store_true")
    c.add_argument("--no-metadata", action="store_true")
    c.add_argument("--limit", type=int, default=None)
    c.set_defaults(func=cmd_convert)

    m = sub.add_parser("compare"); m.add_argument("src"); m.add_argument("dst")
    m.set_defaults(func=cmd_compare)

    x = sub.add_parser("abx"); x.add_argument("pure"); x.add_argument("cal")
    x.add_argument("--out", default=str(config.OUTPUT / "abx")); x.add_argument("--name", default="abx")
    x.set_defaults(func=cmd_abx)

    p = sub.add_parser("profiles"); p.set_defaults(func=cmd_profiles)

    cfg = sub.add_parser("config", help="yapılandırma ve FFmpeg durumunu yazdırır")
    cfg.add_argument("--init", action="store_true", help="config.json yoksa örnekten kopyalar")
    cfg.set_defaults(func=cmd_config)

    d = sub.add_parser("device"); d.add_argument("--drive"); d.add_argument("--backup")
    d.add_argument("--prepared"); d.add_argument("--launch", action="store_true")
    d.add_argument("--cleanup", action="store_true"); d.add_argument("--limit", type=int, default=60)
    d.set_defaults(func=cmd_device)

    ns = ap.parse_args(argv)
    return ns.func(ns)


if __name__ == "__main__":
    sys.exit(main())
