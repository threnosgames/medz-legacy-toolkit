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
"""FFmpeg / ffprobe ham veri boru hattı.

Tüm çağrılar argüman listesiyle yapılır (shell yok), dosya adları Unicode olabilir.
Ham veri aktarımı: f64le (float64) — zincirin hedef hassasiyeti budur.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import numpy as np

from . import config

RAW_DTYPE = {
    "f64le": np.dtype("<f8"),
    "f32le": np.dtype("<f4"),
    "s16le": np.dtype("<i2"),
    "s24le": np.dtype("<i4"),   # 24-bit, 3 byte/sample elleştilir
    "s32le": np.dtype("<i4"),
}


def run(args, stdin: bytes | None = None, timeout: int = 1800):
    """Yerel programı argüman listesiyle çalıştırır → (rc, stdout, stderr)."""
    try:
        p = subprocess.run(
            [str(a) for a in args],
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")
    except FileNotFoundError as exc:
        return 127, b"", f"program bulunamadı: {exc}"


def probe(path: str | Path) -> dict:
    """ffprobe JSON: format + streams."""
    args = [
        config.FFPROBE, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", "-i", str(path),
    ]
    rc, out, err = run(args, timeout=120)
    if rc != 0:
        return {"error": err.strip()[:400]}
    try:
        return json.loads(out.decode("utf-8", "replace"))
    except Exception as exc:
        return {"error": f"ffprobe JSON: {exc}"}


def file_info(path: str | Path) -> dict:
    """Kullanım için normalize edilmiş dosya bilgisi."""
    p = Path(path)
    data = probe(p)
    info = {
        "path": str(p), "name": p.name, "size": p.stat().st_size if p.exists() else 0,
        "ext": p.suffix.lower().lstrip("."), "codec": None, "sample_rate": None,
        "bit_depth": None, "channels": None, "duration": None, "bitrate": None,
        "tags": {}, "error": data.get("error"),
    }
    if info["error"]:
        return info
    fmt = data.get("format", {})
    info["container"] = fmt.get("format_name")
    info["duration"] = float(fmt["duration"]) if fmt.get("duration") else None
    info["bitrate"] = int(fmt["bit_rate"]) if fmt.get("bit_rate") else None
    info["tags"] = dict(fmt.get("tags") or {})

    audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio:
        info["error"] = "ses akışı yok"
        return info
    a = audio[0]
    info["codec"] = a.get("codec_name")
    info["sample_rate"] = int(a["sample_rate"]) if a.get("sample_rate") else None
    info["channels"] = int(a["channels"]) if a.get("channels") else None
    info["bitrate"] = int(a["bit_rate"]) if a.get("bit_rate") else info["bitrate"]
    bps = a.get("bits_per_sample") or a.get("bits_per_raw_sample")
    info["bit_depth"] = int(bps) if bps else None
    info["codec_long"] = a.get("codec_long_name")
    info["profile"] = a.get("profile")
    return info


def decode(path: str | Path, fmt: str = "f64le", target_sr: int | None = None,
           channels: int | None = None, start: float | None = None,
           duration: float | None = None) -> tuple[np.ndarray, int, int]:
    """Dosyayı ham sayıya çözer.

    (n, ch) float64/int16 dizisi, örnekleme hızı, kanal sayısı.
    target_sr verilirse tek resampler kullanılır: SoXR (precision 28).
    """
    src_sr = file_info(path)["sample_rate"]
    if src_sr is None:
        raise ValueError(f"örnekleme hızı okunamadı: {path}")

    args = [config.FFMPEG, "-v", "error", "-nostdin"]
    if start is not None:
        args += ["-ss", str(start)]
    if duration is not None:
        args += ["-t", str(duration)]
    args += ["-i", str(path)]
    if target_sr and src_sr != target_sr:
        args += ["-af", f"aresample={target_sr}:resampler=soxr:precision=28"]
    if channels:
        args += ["-ac", str(channels)]
    args += ["-map", "0:a", "-vn", "-acodec", f"pcm_{fmt}", "-f", fmt, "pipe:1"]

    rc, out, err = run(args)
    if rc != 0:
        raise RuntimeError(f"decode başarısız: {err.strip()[:500]}")

    dtype = RAW_DTYPE[fmt]
    ch = channels or file_info(path)["channels"] or 1
    step = 3 if fmt == "s24le" else dtype.itemsize
    n = len(out) // (step * ch)
    if n == 0:
        raise RuntimeError(f"çözülen veri boş: {path}")

    if fmt == "s24le":
        buf = np.frombuffer(out[: n * 3 * ch], dtype=np.uint8).reshape(-1, 3)
        vals = buf[:, 0].astype(np.int32) | buf[:, 1].astype(np.int32) << 8 | buf[:, 2].astype(np.int32) << 16
        vals = np.where(vals & 0x800000, vals - 0x1000000, vals)
        arr = vals.reshape(n, ch)
        return arr.astype(np.float64) / 8388608.0, target_sr or src_sr, ch

    arr = np.frombuffer(out[: n * step * ch], dtype=dtype).reshape(n, ch)
    return arr, target_sr or src_sr, ch


def decode_float(path: str | Path, target_sr: int | None = None) -> tuple[np.ndarray, int, int]:
    """Her zaman float64 [-1,1] çözümü (kayıtlı bit derinliğinden bağımsız)."""
    info = file_info(path)
    sr = info["sample_rate"]
    ch = info["channels"] or 1
    codec = info["codec"] or ""
    bd = info["bit_depth"] or 16

    if codec.startswith("pcm_f"):
        arr, used_sr, used_ch = decode(path, "f64le", target_sr, ch)
        return arr, used_sr, used_ch

    if codec.startswith("pcm_s") and bd >= 24:
        arr, used_sr, used_ch = decode(path, "s24le", target_sr, ch)
        return arr, used_sr, used_ch

    if bd <= 16:
        arr, used_sr, used_ch = decode(path, "s16le", target_sr, ch)
        return arr.astype(np.float64) / 32768.0, used_sr, used_ch

    arr, used_sr, used_ch = decode(path, "s32le", target_sr, ch)
    return arr.astype(np.float64) / 2147483648.0, used_sr, used_ch


def raw_to_file(arr: np.ndarray, path: str | Path, fmt: str = "f32le") -> None:
    """Analiz için ham veriyi geçici dosyaya yazar (f32/s16/f64)."""
    arr = np.ascontiguousarray(arr)
    if fmt == "s24le":
        v = np.clip(np.round(arr * 8388608.0), -8388608, 8388607).astype(np.int32) & 0xFFFFFF
        Path(path).write_bytes(v.astype(np.uint8).reshape(-1, 3).tobytes())
        return
    np.ascontiguousarray(arr).astype(RAW_DTYPE[fmt]).tofile(str(path))


def encode_raw(raw_path: str | Path, out_path: str | Path, fmt: str, sr: int, ch: int,
               codec: str = "alac", extra: list[str] | None = None) -> tuple[int, str]:
    """Ham dosyadan kodlama (ALAC/M4A). Metadata sonra mutagen ile yazılır."""
    args = [config.FFMPEG, "-v", "error", "-y", "-f", fmt, "-ar", str(sr), "-ac", str(ch),
            "-i", str(raw_path), "-map_metadata", "-1"]
    if extra:
        args += extra
    args += ["-c:a", codec, "-movflags", "+faststart", str(out_path)]
    rc, _, err = run(args)
    return rc, err


def encode_float_to_alac(arr: np.ndarray, out_path: str | Path, sr: int, ch: int,
                         bitdepth: int = 16) -> tuple[int, str]:
    """float64 diziyi s16/s24 ham dosyasından ALAC'a kodlar (16-bit giriş birebir taşınır)."""
    tmp = config.TMP / (Path(out_path).stem + ".raw")
    config.TMP.mkdir(parents=True, exist_ok=True)
    fmt = "s16le" if bitdepth <= 16 else ("s24le" if bitdepth <= 24 else "s32le")
    raw_to_file(arr, tmp, fmt)
    rc, err = encode_raw(tmp, out_path, fmt, sr, ch)
    try:
        tmp.unlink()
    except OSError:
        pass
    return rc, err


def encode_source_copy(src: str | Path, out_path: str | Path,
                       extra: list[str] | None = None) -> tuple[int, str]:
    """Kaynağı decode+re-encode etmeden ALAC'a taşır (bit-perfect PURE yolu)."""
    args = [config.FFMPEG, "-v", "error", "-y", "-i", str(src)]
    if extra:
        args += extra
    args += ["-map", "0:a", "-map_metadata", "0", "-vn", "-c:a", "alac",
             "-movflags", "+faststart", str(out_path)]
    rc, _, err = run(args)
    return rc, err


def write_test_wav(path: str | Path, arr: np.ndarray, sr: int, dtype=np.int16) -> None:
    from scipy.io import wavfile

    wavfile.write(str(path), sr, np.ascontiguousarray(arr.astype(dtype)))


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()
