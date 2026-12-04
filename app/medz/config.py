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
"""Yollar, yapılandırma ve sistem ölçümü.

Yapılandırma katmanları (öncelik sırası):
  1. ``MEDZ_*`` ortam değişkenleri
  2. ``config.json`` (proje kökü; ``MEDZ_CONFIG`` ile başka bir yere taşınabilir,
     gitignore kapsamındadır ve kişisel yollar içerebilir)
  3. güvenli varsayılanlar ve otomatik keşif

Kişisel cihaz, sürücü harfi veya kullanıcı dizini varsayılanı yoktur: yedek
klasörü tanımlı değilse otomatik varsayılmaz, kullanıcıya sorulur. iPod sürücüsü
yalnız salt okunur algılama ile bulunur.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
PROFILES = ROOT / "profiles"
FILTERS = ROOT / "filters"
INPUT = ROOT / "input"
OUTPUT = ROOT / "output"
REPORTS = ROOT / "reports"
TESTS = ROOT / "tests"
TOOLS = ROOT / "tools"
LICENSES = ROOT / "licenses"
EXAMPLES = ROOT / "examples"
TMP = OUTPUT / ".tmp"

CONFIG_FILE = Path(os.environ.get("MEDZ_CONFIG") or (ROOT / "config.json"))
EXAMPLE_FILE = ROOT / "config.example.json"


class ConfigError(RuntimeError):
    """config.json okunamadı veya geçersiz."""


def _read_config_file() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config.json geçersiz JSON: {CONFIG_FILE} ({exc})") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config.json bir JSON nesnesi olmalı: {CONFIG_FILE}")
    return data


_FILE_CFG = _read_config_file()


def get(key: str, env: str | None = None, default=None):
    """Ortam değişkeni → config.json → varsayılan."""
    if env:
        v = os.environ.get(env)
        if v not in (None, ""):
            return v
    v = _FILE_CFG.get(key)
    if v not in (None, ""):
        return v
    return default


# ---------------------------------------------------------------- FFmpeg keşfi
# FFmpeg depoya gömülmez; harici süreç olarak kullanılır (bkz. THIRD_PARTY_NOTICES.md).
_WIN_HINTS = (
    Path("C:/Program Files/FFmpeg/bin"),
    Path("C:/Program Files (x86)/FFmpeg/bin"),
    Path("C:/ffmpeg/bin"),
)


def discover_ffmpeg() -> tuple[str, str, str, bool]:
    """(ffmpeg, ffprobe, kaynak_aciklamasi, bulundu_mu)."""
    exe = get("ffmpeg_exe", "MEDZ_FFMPEG")
    if exe:
        p = Path(str(exe))
        probe = p.parent / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
        return str(p), str(probe), "config: ffmpeg_exe / MEDZ_FFMPEG", p.is_file()

    d = get("ffmpeg_dir", "MEDZ_FFMPEG_DIR")
    if d:
        base = Path(str(d))
        exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        probe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        return str(base / exe_name), str(base / probe_name), f"config: ffmpeg_dir / MEDZ_FFMPEG_DIR ({base})", (base / exe_name).is_file()

    w = shutil.which("ffmpeg")
    if w:
        base = Path(w).parent
        probe = base / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
        return str(w), str(probe), f"PATH: {base}", True

    if os.name == "nt":
        for hint in _WIN_HINTS:
            if (hint / "ffmpeg.exe").is_file():
                return str(hint / "ffmpeg.exe"), str(hint / "ffprobe.exe"), f"keşif: {hint}", True

    # PATH'te varsayılır; yoksa her çağrıda net hata döner (audioio.run → rc 127).
    return "ffmpeg", "ffprobe", "keşif başarısız — PATH veya config.json: ffmpeg_dir gerekir", False


FFMPEG, FFPROBE, FFMPEG_SOURCE, FFMPEG_FOUND = discover_ffmpeg()


def ffmpeg_status() -> tuple[bool, str]:
    """GUI/CLI'nin kullanıcıya göstereceği durum: (bulundu_mu, mesaj)."""
    if FFMPEG_FOUND:
        return True, f"FFmpeg: {FFMPEG} ({FFMPEG_SOURCE})"
    return False, (
        "FFmpeg bulunamadı. PATH'e ekleyin, docs/INSTALL.md kurulumuna bakın veya "
        "config.json içinde 'ffmpeg_dir' / ortam değişkeni MEDZ_FFMPEG tanımlayın. "
        f"(son deneme: {FFMPEG_SOURCE})"
    )


# ---------------------------------------------------------------- cihaz / yedek
# Kişisel otomatik varsayılan yok: tanımlı değilse None döner ve çağıran taraf
# kullanıcıya yolu sorar ya da salt okunur algılama yapar.
BACKUP_DEFAULT: str | None = get("backup_dir", "MEDZ_BACKUP")
IPOD_DRIVE_DEFAULT: str | None = get("ipod_drive", "MEDZ_IPOD_DRIVE")
IPOD_EXE = Path(str(get("iopenpod_exe", "MEDZ_IOPENPOD_EXE") or (TOOLS / "iOpenPod" / "iOpenPod.exe")))
IOPENPOD_URL = "https://github.com/TheRealSavi/iOpenPod"


def ps_script_path() -> Path:
    """Salt okunur iPod algılama betiği: scripts/ (yayınlanan) veya tools/ (yerel)."""
    cfg = get("ps_script", "MEDZ_PS_SCRIPT")
    if cfg:
        return Path(str(cfg))
    for cand in (ROOT / "scripts" / "ipod-algila.ps1", TOOLS / "ipod-algila.ps1"):
        if cand.exists():
            return cand
    return ROOT / "scripts" / "ipod-algila.ps1"

# ---------------------------------------------------------------- hedefler
TARGET_SR = 44100
TARGET_BIT = 16
TP_LIMIT_DB = -1.0          # işlenmiş profiller için tavan
SAFE_HEADROOM_DB = 3.0      # profil uygulamasından önce ayrılan emniyet payı
RAM_MIN_FREE_MIB = 2048     # bundan az serbest RAM varsa yeni dönüştürme yok

LOSSLESS_CODECS = {
    "flac": "FLAC",
    "alac": "ALAC",
    "pcm_s16le": "PCM/WAV",
    "pcm_s24le": "PCM/WAV",
    "pcm_s32le": "PCM/WAV",
    "pcm_f32le": "PCM/WAV",
    "pcm_f64le": "PCM/WAV",
    "pcm_s16be": "PCM/AIFF",
    "pcm_s24be": "PCM/AIFF",
    "adpcm": "ADPCM",
    "wavpack": "WavPack",
    "tta": "TrueAudio",
    "ape": "APE",
}
LOSSY_CODECS = {
    "mp3": "MP3",
    "aac": "AAC",
    "libfdk_aac": "AAC",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "wmav2": "WMA",
    "pcm_s8": "8-bit (kayıplı/düşük)",
}

# ---------------------------------------------------------------- yardımcı


def ensure_dirs() -> None:
    for p in (PROFILES, FILTERS, INPUT, OUTPUT, REPORTS, TESTS, EXAMPLES, TMP):
        p.mkdir(parents=True, exist_ok=True)


def write_default_config() -> Path:
    """config.json yoksa config.example.json'dan başlangıç kopyası üretir."""
    if CONFIG_FILE.exists():
        return CONFIG_FILE
    if not EXAMPLE_FILE.exists():
        raise ConfigError(f"{EXAMPLE_FILE} bulunamadı")
    CONFIG_FILE.write_text(EXAMPLE_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    return CONFIG_FILE


def config_summary() -> dict:
    """Teşhis özeti: anahtar/değer içermez, yalnız yapılandırılmış alan adları."""
    return {
        "root": str(ROOT),
        "config_file": str(CONFIG_FILE),
        "config_file_exists": CONFIG_FILE.exists(),
        "configured_keys": sorted(_FILE_CFG.keys()),
        "backup_defined": BACKUP_DEFAULT is not None,
        "ipod_drive_defined": IPOD_DRIVE_DEFAULT is not None,
        "ffmpeg_found": FFMPEG_FOUND,
        "ffmpeg_source": FFMPEG_SOURCE,
        "python": sys.version.split()[0],
        "platform": os.name,
    }


def free_ram_mib() -> int | None:
    """Windows GlobalMemoryStatusEx ile serbest fiziksel RAM (MiB)."""
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        return int(st.ullAvailPhys / (1024 * 1024))
    except Exception:
        return None


def ram_ok() -> tuple[bool, int | None]:
    free = free_ram_mib()
    return (free is None or free >= RAM_MIN_FREE_MIB), free


def db2lin(db: float) -> float:
    return 10.0 ** (db / 20.0)


def lin2db(x: float) -> float:
    import math

    if x <= 0:
        return -999.0
    return 20.0 * math.log10(x)
