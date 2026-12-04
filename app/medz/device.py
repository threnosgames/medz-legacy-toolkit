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
"""DEVICE MANAGER — iPod algılama, kapasite, yedek ve iOpenPod.

Bu modül cihazda YAZMA yapmaz. Tüm işlemler salt okunur ölçümdür; gerçek
senkronizasyon/cleanup kullanıcı tarafından iOpenPod üzerinden başlatılır.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from . import config
from .analysis import AUDIO_EXT, metadata
from .audioio import run, file_info

_PS = str(config.ps_script_path())


def detect_device() -> dict:
    """USB'de Apple iPod var mı, hangi sürücü harfine bağlı (salt okunur)."""
    if not Path(_PS).exists():
        return {"found": False, "error": f"PS betiği yok: {_PS}"}
    rc, out, err = run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", _PS], timeout=120)
    if rc != 0:
        return {"found": False, "error": err.strip()[:300]}
    txt = out.decode("utf-8", "replace").strip() if isinstance(out, bytes) else str(out).strip()
    if not txt:
        return {"found": False, "error": "çıktı boş"}
    try:
        data = json.loads(txt)
    except Exception as exc:
        return {"found": False, "error": f"JSON: {exc}"}
    if isinstance(data, dict) and data.get("error"):
        return data
    drives = data if isinstance(data, list) else [data]
    drives = [d for d in drives if d]
    return {"found": bool(drives), "drives": drives}


def _drive_root(letter: str) -> Path:
    letter = letter.upper().rstrip(":\\")
    return Path(f"{letter}:/")


def device_status(letter: str | None = None) -> dict:
    """Cihazın iç yapısını salt okunur sayar (yazma yok)."""
    det = detect_device()
    if not det.get("found"):
        return {"error": det.get("error", "iPod bulunamadı"), "detect": det}
    det_letters = [str(d.get("drive", "")).upper().rstrip(":\\") for d in det["drives"]]
    want = str(letter or config.IPOD_DRIVE_DEFAULT or "").upper().rstrip(":\\")
    drive = want if want in det_letters else det_letters[0]
    root = _drive_root(drive)
    info = next((d for d in det["drives"] if str(d.get("drive", "")).upper().startswith(drive)),
                det["drives"][0])

    music = root / "iPod_Control" / "Music"
    files: list[Path] = []
    if music.exists():
        files = [p for p in music.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXT]
    artwork = root / "iPod_Control" / "Artwork"
    device_dir = root / "iPod_Control" / "Device"

    status = {
        "drive": drive, "label": info.get("label"), "filesystem": info.get("fs"),
        "total_bytes": info.get("size"), "free_bytes": info.get("free"),
        "model": info.get("model"), "mount": str(root),
        "music_files": len(files),
        "music_bytes": sum(p.stat().st_size for p in files),
        "artwork_files": len(list(artwork.glob("*"))) if artwork.exists() else 0,
        "has_iTunesCDB": (root / "iPod_Control" / "iTunes" / "iTunesCDB").exists(),
        "has_HashInfo": (device_dir / "HashInfo").exists() if device_dir.exists() else False,
        "device_files": sorted(p.name for p in device_dir.iterdir()) if device_dir.exists() else [],
        "dcim": len(list((root / "DCIM").rglob("*"))) if (root / "DCIM").exists() else 0,
        "recordings": len(list((root / "Recordings").rglob("*"))) if (root / "Recordings").exists() else 0,
        "write_attempted": False,
    }
    return status


def backup_status(path: str | Path | None = None) -> dict:
    raw = path or config.BACKUP_DEFAULT
    if not raw:
        return {
            "path": None, "exists": False,
            "error": "yedek yolu tanımlı değil — config.json 'backup_dir' veya MEDZ_BACKUP "
                     "ortam değişkenini ayarla",
        }
    p = Path(raw)
    if not p.exists():
        return {"path": str(p), "exists": False}
    files = [x for x in p.rglob("*") if x.is_file() and x.suffix.lower() in AUDIO_EXT]
    music = p / "iPod_Control" / "Music"
    return {
        "path": str(p), "exists": True,
        "audio_files": len(files),
        "audio_bytes": sum(x.stat().st_size for x in files),
        "total_bytes": sum(x.stat().st_size for x in p.rglob("*") if x.is_file()),
        "has_iPod_Control": (p / "iPod_Control").exists(),
        "has_Music": music.exists(),
        "music_files": len([x for x in music.rglob("*") if x.is_file()]) if music.exists() else 0,
        "has_iTunesCDB": (p / "iPod_Control" / "iTunes" / "iTunesCDB").exists(),
        "has_HashInfo": (p / "iPod_Control" / "Device" / "HashInfo").exists(),
        "has_html_catalog": any(p.glob("*.html")),
        "has_m3u8_catalog": any(p.glob("*.m3u8")),
    }


def prepared_inventory(path: str | Path | None = None) -> dict:
    d = Path(path or config.OUTPUT)
    if not d.exists():
        return {"path": str(d), "exists": False}
    alac = [x for x in d.rglob("*.m4a") if x.is_file()]
    other = [x for x in d.rglob("*") if x.is_file() and x.suffix.lower() not in (".m4a", ".raw")]
    total = sum(x.stat().st_size for x in alac)
    return {"path": str(d), "exists": True, "alac_files": len(alac), "alac_bytes": total,
            "other_files": len(other)}


def sync_preview(device_letter: str | None = None, prepared: str | Path | None = None) -> dict:
    """Hazırlanan ALAC arşivinin cihaz boş alanına sığma önizlemesi (yazma yok)."""
    st = device_status(device_letter)
    inv = prepared_inventory(prepared)
    if st.get("error"):
        return {"error": st["error"], "prepared": inv}
    free = st.get("free_bytes") or 0
    need = inv.get("alac_bytes") or 0
    return {
        "device": {"drive": st["drive"], "label": st["label"], "free_bytes": free,
                   "total_bytes": st["total_bytes"], "music_files_on_device": st["music_files"]},
        "prepared": {"dir": inv.get("path"), "files": inv.get("alac_files"), "bytes": need},
        "fits": need <= free,
        "headroom_bytes": free - need,
        "steps": [
            f"1. Uygulamanın DSP ENGINE bölümünde hedef klasörü {config.OUTPUT} olarak ayarla",
            "2. iOpenPod'u aç (DEVICE MANAGER → iOpenPod Başlat), cihazı seç",
            "3. iOpenPod'da 'Draft all changes' / değişiklik önizlemesini incele",
            "4. Lossy→AAC otomatik dönüşümünü KAPAT (AAC'ye zorunlu dönüşüm yapılmasın)",
            "5. Onaylarsan Sync başlat; bitince güvenli çıkarma yap",
        ],
    }


def cleanup_preview(device_letter: str | None = None, limit: int | None = None) -> dict:
    """Cihazdaki eski müziklerin salt okunur temizleme önizlemesi.

    Silme burada YAPILMAZ. Kullanıcıya iOpenPod üzerinden veritabanıyla uyumlu
    temizleme yolu gösterilir; iPod_Control/DCIM/Recordings elle silinmemeli.
    """
    st = device_status(device_letter)
    if st.get("error"):
        return {"error": st["error"]}
    root = _drive_root(st["drive"])
    music = root / "iPod_Control" / "Music"
    rows = []
    files = sorted([p for p in music.rglob("*") if p.is_file()]) if music.exists() else []
    for i, f in enumerate(files):
        if limit and i >= limit:
            break
        m = metadata(f)
        fi = file_info(f)
        rows.append({
            "file": str(f), "codec": fi.get("codec"), "sr": fi.get("sample_rate"),
            "bits": fi.get("bit_depth"), "duration": fi.get("duration"),
            "size": f.stat().st_size,
            "title": m.get("tags", {}).get("title") or m.get("tags", {}).get("©nam"),
            "artist": m.get("tags", {}).get("artist") or m.get("tags", {}).get("©ART"),
            "album": m.get("tags", {}).get("album") or m.get("tags", {}).get("©alb"),
            "cover": m.get("cover"),
        })
    return {
        "drive": st["drive"], "total_files": len(files), "shown": len(rows),
        "rows": rows,
        "safe_path": [
            "iOpenPod'u aç → cihazı seç → Music sayfasında silinecek parçaları/albümleri işaretle",
            "'Draft all changes' önizlemesini gör: silme + veritabanı güncellemesi birlikte listelenir",
            "Onaylayıp Sync yap; iPod_Control/DCIM/Recordings klasörlerini MANUEL silme",
            "Silmeden önce yedek klasörünün (config.json: backup_dir) güncel olduğunu doğrula",
        ],
        "warning": "Bu önizleme salt okunurdur; hiçbir dosya silinmedi. Cihaz DB'si (iTunesCDB, "
                   "mhbd başlıklı) doğrudan elle düzenlenmemeli — imzalama/HASH72 bozulur.",
    }


def launch_iopenpod() -> dict:
    """iOpenPod.exe'i başlatır (GUI penceresi; konsol açmaz)."""
    exe = Path(config.IPOD_EXE)
    if not exe.exists():
        return {"started": False, "error": f"exe yok: {exe}"}
    p = subprocess.Popen([str(exe)], cwd=str(exe.parent))
    time.sleep(2.0)
    alive = p.poll() is None
    return {"started": alive, "pid": p.pid, "exe": str(exe),
            "note": "GUI penceresi açılır; senkronizasyon onayı kullanıcıya aittir."}


def eject_guidance(letter: str | None = None) -> str:
    det = detect_device()
    drives = [str(d.get("drive", "")).upper().rstrip(":\\") for d in det.get("drives", [])] if det.get("found") else []
    drive = (letter or config.IPOD_DRIVE_DEFAULT or (drives[0] if drives else "")).upper().rstrip(":\\")
    if drive:
        return (f"Sürücü {drive}: üzerindeki iş bittikten sonra Windows'ta '{drive}:' sürücüsüne "
                "sağ tık → Çıkar. Apple cihazlarında fiziksel çıkarmadan önce veritabanı "
                "yazımının bittiğinden emin ol.")
    return ("Bağlı iPod sürücüsü algılanmadı. Cihaz takılıyken Windows'ta ilgili sürücüye "
            "sağ tık → Çıkar; fiziksel çıkarmadan önce veritabanı yazımının bittiğinden emin ol.")
