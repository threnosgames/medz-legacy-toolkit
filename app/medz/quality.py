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
"""QUALITY LAB — çıktı doğrulama, karşılaştırma ve ABX çiftleri."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from . import analysis, config
from .audioio import decode, decode_float, encode_raw, file_info, raw_to_file, run


def pcm_md5(path: str | Path, bitdepth: int = 16) -> tuple[str, int, int, int]:
    """Dosyanın s16 PCM md5'i + (örnek, sr, kanal)."""
    fmt = "s16le" if bitdepth <= 16 else ("s24le" if bitdepth <= 24 else "s32le")
    arr, sr, ch = decode(path, fmt)
    return hashlib.md5(np.ascontiguousarray(arr).tobytes()).hexdigest(), int(arr.shape[0]), sr, ch


def compare(src: str | Path, dst: str | Path) -> dict:
    """Kaynak ↔ çıktı teknik karşılaştırması."""
    i_src, i_dst = file_info(src), file_info(dst)
    out = {"src": str(src), "dst": str(dst),
           "src_codec": i_src.get("codec"), "dst_codec": i_dst.get("codec"),
           "src_sr": i_src.get("sample_rate"), "dst_sr": i_dst.get("sample_rate"),
           "src_bits": i_src.get("bit_depth"), "dst_bits": i_dst.get("bit_depth"),
           "src_ch": i_src.get("channels"), "dst_ch": i_dst.get("channels"),
           "src_dur": i_src.get("duration"), "dst_dur": i_dst.get("duration"),
           "src_size": i_src.get("size"), "dst_size": i_dst.get("size"),
           "checks": []}
    src_bd = i_src.get("bit_depth") or 16
    md5s, ns_s, sr_s, ch_s = pcm_md5(src, src_bd)
    md5d, ns_d, sr_d, ch_d = pcm_md5(dst, i_dst.get("bit_depth") or 16)
    out["src_md5"] = md5s
    out["dst_md5"] = md5d
    out["bit_exact"] = (md5s == md5d and sr_s == sr_d and ch_s == ch_d)
    out["checks"].append(
        "PCM birebir" if out["bit_exact"] else
        f"PCM farklı (kaynak {sr_s} Hz/{ch_s} ch/{src_bd} bit → çıktı {sr_d} Hz/{ch_d} ch/{i_dst.get('bit_depth')} bit)")

    a_src = analysis.analyze(src)
    a_dst = analysis.analyze(dst)
    out["src_lufs"] = (a_src.get("analysis") or {}).get("lufs_i")
    out["dst_lufs"] = (a_dst.get("analysis") or {}).get("lufs_i")
    out["src_tp"] = (a_src.get("analysis") or {}).get("true_peak_db")
    out["dst_tp"] = (a_dst.get("analysis") or {}).get("true_peak_db")
    out["dst_clipped"] = bool((a_dst.get("analysis") or {}).get("clipped_samples", 0))
    if out["dst_tp"] is not None and out["dst_tp"] > 0:
        out["checks"].append(f"ÇIKTI CLIP: {out['dst_tp']} dBTP")
    elif out["dst_tp"] is not None:
        out["checks"].append(f"True Peak {out['dst_tp']} dBTP (≤ 0 dBFS)")

    m_src = analysis.metadata(src)
    m_dst = analysis.metadata(dst)
    keep = []
    for k in ("title", "©nam", "artist", "©ART", "album", "©alb", "albumartist", "aART",
              "date", "year", "genre", "©gen", "track", "disc"):
        a = m_src.get("tags", {}).get(k)
        b = m_dst.get("tags", {}).get(k)
        if a is not None:
            keep.append((k, a, b, a == b))
    out["metadata"] = [{"key": k, "src": a, "dst": b, "kept": same} for k, a, b, same in keep]
    out["cover_src"] = m_src.get("cover")
    out["cover_dst"] = m_dst.get("cover")
    if out["cover_src"] and not out["cover_dst"]:
        out["checks"].append("KAYIP: albüm kapağı çıktıya taşınmadı")
    return out


# ------------------------------------------------------------------- ABX
def _set_lufs(src: str | Path, dst: str | Path, target_lufs: float | None,
              rng_seed: int = 7) -> dict:
    """Sabit gain ile LUFS eşitleme (dinamik sıkıştırma yok) + TPDF dither + ALAC."""
    arr, sr, ch = decode_float(src)
    cur = (analysis.analyze(src).get("analysis") or {}).get("lufs_i")
    delta = 0.0 if (cur is None or target_lufs is None) else (target_lufs - cur)
    if delta:
        arr = arr * config.db2lin(delta)

    peak = float(np.abs(arr).max()) if arr.size else 0.0
    if peak > 1.0:
        arr = arr / peak

    rng = np.random.default_rng(rng_seed)
    v = arr.astype(np.float64) * 32768.0 + (rng.random(arr.shape) - rng.random(arr.shape))
    s16 = np.clip(np.round(v), -32768, 32767).astype(np.int16)

    tmp = config.TMP / (Path(dst).stem + ".abx.raw")
    raw_to_file(s16, tmp, "s16le")
    rc, err = encode_raw(tmp, dst, "s16le", sr, ch)
    try:
        tmp.unlink()
    except OSError:
        pass
    if rc != 0:
        raise RuntimeError(err[:300])
    out = analysis.analyze(dst)
    return {"target_lufs": target_lufs, "gain_applied_db": round(delta, 3),
            "measured_lufs": (out.get("analysis") or {}).get("lufs_i"),
            "measured_tp": (out.get("analysis") or {}).get("true_peak_db")}


def abx_pair(pure_path: str | Path, cal_path: str | Path, out_dir: str | Path,
             name: str = "abx") -> dict:
    """Aynı parçanın PURE ve kalibre sürümlerini ses seviyesi eşlenmiş olarak hazırlar."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = analysis.analyze(pure_path)
    target = (base.get("analysis") or {}).get("lufs_i")

    a = out_dir / f"{name}_A.m4a"
    b = out_dir / f"{name}_B.m4a"
    ra = _set_lufs(pure_path, a, target)
    rb = _set_lufs(cal_path, b, target)
    man = {
        "name": name,
        "reference_pure": str(pure_path),
        "reference_calibrated": str(cal_path),
        "file_A": str(a), "file_B": str(b),
        "target_lufs": target,
        "A_lufs": ra["measured_lufs"], "B_lufs": rb["measured_lufs"],
        "A_tp": ra["measured_tp"], "B_tp": rb["measured_tp"],
        "note": "Ses seviyesi sabit gain ile eşitlendi; sıkıştırma yok. "
                "A/B etiketleri sabittir: A=PURE, B=kalibre. Kör test için dosyaları karıştırın.",
        "listening_not_verified": True,
    }
    (out_dir / f"{name}_manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    return man
