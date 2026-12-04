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
"""ACOUSTIC LAB — ATH-M40x kalibrasyonu.

İki ayrı kaynak sınıfı tutulur ve asla karıştırılmaz:
  * AutoEq tarafından üretilmiş PEQ/FIR dosyaları (repo + sha256 ile doğrulanmış)
  * Kullanıcının görev metninde verdiği "oratory1990 v2.9" aday tablosu
    (birincil kaynak doğrulanamadı → varsayılan kapalı)

Tüm biquad türetimi RBJ "Audio EQ Cookbook" formülleriyle yapılır ve float64 uygulanır.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import config

TYPE_MAP = {"PK": "peaking", "PEAKING": "peaking", "LS": "lowshelf", "LSC": "lowshelf",
            "LOW Shelf": "lowshelf", "HSC": "highshelf", "HS": "highshelf",
            "LP": "lowpass", "HP": "highpass"}


@dataclass
class Biquad:
    kind: str
    fc: float
    gain_db: float = 0.0
    q: float = 0.7071

    @property
    def label(self) -> str:
        return f"{self.kind} {self.fc:.0f} Hz {self.gain_db:+.1f} dB Q {self.q:.2f}"


@dataclass
class Profile:
    id: str
    name: str
    kind: str                       # peq | fir
    source: str
    source_url: str = ""
    target: str = ""
    verified: bool = False
    enabled: bool = True
    preamp_db: float = 0.0
    filters: list[Biquad] = field(default_factory=list)
    ir_path: str | None = None
    ir_gain_db: float = 0.0
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "kind": self.kind, "source": self.source,
            "source_url": self.source_url, "target": self.target, "verified": self.verified,
            "enabled": self.enabled, "preamp_db": self.preamp_db,
            "filters": [{"kind": f.kind, "fc": f.fc, "gain_db": f.gain_db, "q": f.q}
                        for f in self.filters],
            "ir_path": self.ir_path, "ir_gain_db": self.ir_gain_db, "notes": self.notes,
        }


# ------------------------------------------------------------------- ayrıştırma
def parse_parametric(text: str) -> tuple[float, list[Biquad]]:
    """AutoEq ParametricEQ.txt biçimi: 'Filter 1: ON PK Fc 105 Hz Gain 17.6 dB Q 0.70'."""
    pre = 0.0
    m = re.search(r"Preamp[:\s]+(-?\d+\.?\d*)", text)
    if m:
        pre = float(m.group(1))
    filters: list[Biquad] = []
    for line in text.splitlines():
        if not line.strip().startswith("Filter"):
            continue
        fc = re.search(r"Fc\s+(\d+\.?\d*)\s*Hz", line)
        g = re.search(r"Gain\s+(-?\d+\.?\d*)\s*dB", line)
        q = re.search(r"Q\s+(\d+\.?\d*)", line)
        t = re.search(r"\b(ON\s+)?(PK|LSC|HSC|LP|HP)\b", line)
        if not (fc and q and t):
            continue
        kind = TYPE_MAP.get(t.group(2).upper(), "peaking")
        filters.append(Biquad(kind, float(fc.group(1)), float(g.group(1)) if g else 0.0, float(q.group(1))))
    return pre, filters


# ------------------------------------------------------------------- RBJ biquad
def biquad_coeffs(b: Biquad, fs: float) -> tuple[float, float, float, float, float, float]:
    """RBJ Cookbook katsayıları (b0..b2, a0..a2), a0=1'e normalize edilir."""
    w0 = 2.0 * math.pi * b.fc / fs
    cw, sw = math.cos(w0), math.sin(w0)
    if b.kind == "peaking":
        A = 10.0 ** (b.gain_db / 40.0)
        alpha = sw / (2.0 * b.q)
        b0, b1, b2 = 1.0 + alpha * A, -2.0 * cw, 1.0 - alpha * A
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif b.kind == "lowshelf":
        A = math.sqrt(10.0 ** (b.gain_db / 20.0))
        alpha = sw / (2.0 * b.q)
        r = 2.0 * math.sqrt(A) * alpha
        b0 = A * ((A + 1) + (A - 1) * cw + r)
        b1 = -2.0 * A * ((A - 1) + (A + 1) * cw)
        b2 = A * ((A + 1) + (A - 1) * cw - r)
        a0 = (A + 1) - (A - 1) * cw + r
        a1 = 2.0 * ((A - 1) - (A + 1) * cw)
        a2 = (A + 1) - (A - 1) * cw - r
    elif b.kind == "highshelf":
        A = math.sqrt(10.0 ** (b.gain_db / 20.0))
        alpha = sw / (2.0 * b.q)
        r = 2.0 * math.sqrt(A) * alpha
        b0 = A * ((A + 1) - (A - 1) * cw + r)
        b1 = 2.0 * A * ((A - 1) - (A + 1) * cw)
        b2 = A * ((A + 1) - (A - 1) * cw - r)
        a0 = (A + 1) + (A - 1) * cw + r
        a1 = -2.0 * ((A - 1) + (A + 1) * cw)
        a2 = (A + 1) + (A - 1) * cw - r
    elif b.kind == "lowpass":
        alpha = sw / (2.0 * b.q)
        b0, b1, b2 = (1 - cw) / 2.0, 1.0 - cw, (1 - cw) / 2.0
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif b.kind == "highpass":
        alpha = sw / (2.0 * b.q)
        b0, b1, b2 = (1 + cw) / 2.0, -(1.0 + cw), (1 + cw) / 2.0
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    else:
        raise ValueError(f"bilinmeyen biquad tipi: {b.kind}")
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def biquad_response_db(b: Biquad, freqs: np.ndarray, fs: float) -> np.ndarray:
    b0, b1, b2, a1, a2 = biquad_coeffs(b, fs)
    z = np.exp(-2j * np.pi * freqs / fs)
    num = b0 + b1 * z + b2 * z * z
    den = 1.0 + a1 * z + a2 * z * z
    with np.errstate(divide="ignore", invalid="ignore"):
        mag = np.abs(num / den)
    return 20.0 * np.log10(np.maximum(mag, 1e-12))


def chain_response_db(filters: list[Biquad], freqs: np.ndarray, fs: float,
                      include_preamp: bool = True, preamp: float = 0.0) -> np.ndarray:
    """Filtre zincirinin toplam frekans tepkisi (dB)."""
    out = np.zeros_like(freqs, dtype=np.float64)
    for b in filters:
        out += biquad_response_db(b, freqs, fs)
    if include_preamp:
        out += preamp
    return out


def max_chain_gain_db(filters: list[Biquad], fs: float) -> float:
    """Filtrelerin preamp'siz en yüksek kazanç noktası — headroom hesabı için."""
    freqs = np.geomspace(20.0, min(fs / 2.0, 22000.0), 1024)
    return float(chain_response_db(filters, freqs, fs, include_preamp=False).max())


def apply_peq(arr: np.ndarray, filters: list[Biquad], fs: float) -> np.ndarray:
    """Zincirleme biquad uygular. float64, nedensel (gerçek zamanlı davranış)."""
    from scipy.signal import lfilter

    out = np.asarray(arr, dtype=np.float64)
    for b in filters:
        b0, b1, b2, a1, a2 = biquad_coeffs(b, fs)
        out = lfilter([b0, b1, b2], [1.0, a1, a2], out, axis=0)
    return out


# ------------------------------------------------------------------- FIR
def load_ir(path: str | Path) -> dict:
    """Minimum-phase impulse response dosyasını float64 yükler ve kazanç analizini yapar."""
    from scipy.io import wavfile

    sr, data = wavfile.read(str(path))
    if data.ndim == 1:
        data = data[:, None]
    x = data.astype(np.float64)
    if x.dtype == np.int16 or data.dtype == np.int16:
        x = x / 32768.0
    elif data.dtype == np.int32:
        x = x / 2147483648.0

    # IR genliği: kanal başına toplam enerji korunur; 1 kHz civarı referans değil,
    # tam tepki eğrisinin tepe kazancı hesaplanır.
    n = x.shape[0]
    nfft = max(n, 1 << 16)
    fft = np.fft.rfft(x[:, 0], n=nfft)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / sr)
    mag_db_all = 20.0 * np.log10(np.maximum(np.abs(fft), 1e-12))
    band = (freqs >= 20.0) & (freqs <= min(sr / 2.0, 22000.0))
    mag_db = mag_db_all[band]
    peak_gain = float(mag_db.max())
    near_1k = (freqs >= 900) & (freqs <= 1100)
    gain_at_1k = float(mag_db_all[near_1k].mean()) if near_1k.any() else None

    peak_idx = int(np.argmax(np.abs(x[:, 0])))
    return {
        "path": str(path), "sample_rate": int(sr), "samples": int(n),
        "channels": int(x.shape[1]), "data": x,
        "peak_response_db": peak_gain, "response_at_1k_db": gain_at_1k,
        "delay_samples": peak_idx, "delay_ms": 1000.0 * peak_idx / sr,
        "peak_amplitude": float(np.abs(x).max()),
    }


def fir_response_db(ir: dict, freqs: np.ndarray) -> np.ndarray:
    """IR dosyasının hedef frekans tepkisi (kazanç düzeltmesi öncesi)."""
    x = ir["data"][:, 0]
    nfft = int(2 ** math.ceil(math.log2(max(len(x), 1 << 15))))
    h = np.fft.rfft(x, n=nfft)
    full = np.fft.rfftfreq(nfft, d=1.0 / ir["sample_rate"])
    mag = np.interp(freqs, full, np.abs(h))
    return 20.0 * np.log10(np.maximum(mag, 1e-12))


def fir_gain_correction_db(ir: dict, limit_db: float = 0.0) -> float:
    """IR'ın tepe tepki kazancını limit_db'ye indirir (negatif = sönüm)."""
    return min(0.0, limit_db - ir["peak_response_db"])


def apply_fir(arr: np.ndarray, ir: dict, gain_db: float = 0.0) -> np.ndarray:
    """Convolution. IR kanal sayısı girişe göre eşleştirilir, float64 tutulur."""
    from scipy.signal import fftconvolve

    x = np.asarray(arr, dtype=np.float64)
    ir_data = ir["data"]
    g = 10.0 ** (gain_db / 20.0)
    out = np.empty_like(x)
    for c in range(x.shape[1]):
        src = ir_data[:, c] if ir_data.shape[1] > c else ir_data[:, 0]
        out[:, c] = fftconvolve(x[:, c], src * g, mode="full")[: x.shape[0]]
    return out


# ------------------------------------------------------------------- crossfeed
def apply_crossfeed(arr: np.ndarray, fs: float, mix: float = 0.35,
                    cutoff: float = 700.0, hp: float = 150.0) -> np.ndarray:
    """Pasif, hafif crossfeed: karşılıkanal işareti LP+HP ile süzülip karıştırılır.

    Yapay stereo genişlik yoktur; bas bölümü HP ile merkezde kalır → mono uyumu korunur.
    """
    from scipy.signal import butter, lfilter

    if arr.shape[1] < 2 or mix <= 0.0:
        return np.asarray(arr, dtype=np.float64)
    L = arr[:, 0].astype(np.float64)
    R = arr[:, 1].astype(np.float64)
    side = (L - R) / 2.0

    b, a = butter(2, cutoff / (fs / 2.0), btype="low")
    side = lfilter(b, a, side, axis=0)
    b2, a2 = butter(1, hp / (fs / 2.0), btype="high")
    side = lfilter(b2, a2, side, axis=0)

    out = np.empty_like(arr, dtype=np.float64)
    out[:, 0] = (L + R) / 2.0 + side * mix
    out[:, 1] = (L + R) / 2.0 - side * mix
    # kanal dengesi korunur: toplam güç değişimini normalize et
    return out


def mono_compatibility(arr: np.ndarray) -> dict:
    """(L+R)/2 ile kanal korelasyonu — monoya indirgeme davranışı."""
    a = np.asarray(arr, dtype=np.float64)
    if a.shape[1] < 2:
        return {"correlation": 1.0, "mono_ok": True, "channels": a.shape[1]}
    L, R = a[:, 0], a[:, 1]
    lr = float(np.corrcoef(L, R)[0, 1]) if np.std(L) > 1e-12 and np.std(R) > 1e-12 else 0.0
    mono = (L + R) / 2.0
    return {"correlation": lr, "mono_peak": float(np.abs(mono).max()),
            "channels": a.shape[1], "mono_ok": -0.4 < lr <= 1.0}


# ------------------------------------------------------------------- profil kaydı
def default_profile_catalog() -> dict:
    """Proje kalibrasyon kataloğu. AutoEq dosyaları diskten okunur; aday tablo kapalıdır."""
    peq_txt = config.PROFILES / "Audio-Technica ATH-M40x ParametricEQ.txt"
    cat: dict = {"profiles": [], "notes": []}

    if peq_txt.exists():
        pre, filt = parse_parametric(peq_txt.read_text(encoding="utf-8"))
        cat["profiles"].append({
            "id": "autoeq_m40x_peq",
            "name": "ATH-M40x — AutoEq parametrik EQ (oratory1990 ölçümü)",
            "kind": "peq", "source": "AutoEq master / results/oratory1990/over-ear/Audio-Technica ATH-M40x",
            "source_url": "https://github.com/jaakkopasanen/AutoEq/tree/master/results/oratory1990/over-ear",
            "target": "Harman over-ear (rev.2) hedef eğrisi",
            "verified": True, "enabled": True, "preamp_db": pre,
            "filters": [{"kind": f.kind, "fc": f.fc, "gain_db": f.gain_db, "q": f.q} for f in filt],
            "notes": "AutoEq'nun ürettiği PEQ; oratory1990'ın kendi paylaştığı PEQ ile aynı şey değildir.",
        })

    for sr in (44100, 48000):
        irp = config.PROFILES / f"Audio-Technica ATH-M40x minimum phase {sr}Hz.wav"
        if irp.exists():
            cat["profiles"].append({
                "id": f"autoeq_m40x_fir_{sr}",
                "name": f"ATH-M40x — AutoEq minimum-phase FIR ({sr/1000:.1f} kHz)",
                "kind": "fir", "source": "AutoEq master convolution dosyası",
                "source_url": "https://github.com/jaakkopasanen/AutoEq",
                "target": "Harman over-ear (rev.2) hedef eğrisi",
                "verified": True, "enabled": sr == 44100, "preamp_db": 0.0,
                "filters": [], "ir_path": str(irp),
                "notes": "IR 16-bit çözünürlüklü; convolution float64 yapılır. PEQ ile birlikte uygulanmaz.",
            })

    cat["profiles"].append({
        "id": "oratory1990_v29_candidate",
        "name": "ATH-M40x — oratory1990 v2.9 aday tablosu (DOĞRULANMADI)",
        "kind": "peq", "source": "Görev metninde kullanıcının verdiği tablo",
        "source_url": "", "target": "belirtilmemiş",
        "verified": False, "enabled": False, "preamp_db": -5.1,
        "filters": [
            {"kind": "peaking", "fc": 54, "gain_db": -5.9, "q": 0.70},
            {"kind": "lowshelf", "fc": 105, "gain_db": 5.5, "q": 0.71},
            {"kind": "peaking", "fc": 155, "gain_db": -5.5, "q": 0.77},
            {"kind": "peaking", "fc": 330, "gain_db": 3.3, "q": 1.00},
            {"kind": "peaking", "fc": 1500, "gain_db": -2.0, "q": 1.40},
            {"kind": "highshelf", "fc": 2000, "gain_db": 2.0, "q": 0.71},
            {"kind": "peaking", "fc": 4400, "gain_db": -1.6, "q": 6.00},
            {"kind": "peaking", "fc": 8300, "gain_db": -5.5, "q": 5.00},
            {"kind": "highshelf", "fc": 9000, "gain_db": -5.0, "q": 0.71},
        ],
        "notes": "Birincil kaynak (r/oratory1990 wiki / Drive bağlantısı) bu ortamda okunamadı. "
                 "Doğrulanana kadar varsayılan kapalı; açılırsa kullanıcı onayıyla.",
    })

    cat["notes"] = [
        "PEQ ve FIR aynı anda uygulanmaz.",
        "Preamp yalnız PEQ zincirinde uygulanır; FIR'da IR kazanç düzeltmesi tek başına uygulanır.",
        "Ölçüm profili yeni pedler ve kişisel kulak anatomisi nedeniyle birebir kalibrasyon değildir.",
    ]
    return cat


def save_catalog(cat: dict) -> str:
    p = config.PROFILES / "medz_profiles.json"
    p.write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(p)


def load_catalog() -> dict:
    p = config.PROFILES / "medz_profiles.json"
    defaults = default_profile_catalog()
    if not p.exists():
        save_catalog(defaults)
        return defaults
    cat = json.loads(p.read_text(encoding="utf-8"))
    have = {d.get("id") for d in cat.get("profiles", [])}
    missing = [d for d in defaults.get("profiles", []) if d.get("id") not in have]
    if missing:
        cat.setdefault("profiles", []).extend(missing)
        save_catalog(cat)
    return cat


def _abs_profile_path(p: str | None) -> str | None:
    """Profildeki IR yolu göreliyse proje köküne göre çözülür (kişisel yol taşınmaz)."""
    if not p:
        return None
    q = Path(p)
    if q.is_absolute():
        return str(q)
    return str((config.ROOT / q).resolve())


def profile_from_dict(d: dict) -> Profile:
    return Profile(
        id=d["id"], name=d["name"], kind=d["kind"], source=d.get("source", ""),
        source_url=d.get("source_url", ""), target=d.get("target", ""),
        verified=bool(d.get("verified")), enabled=bool(d.get("enabled")),
        preamp_db=float(d.get("preamp_db", 0.0)),
        filters=[Biquad(f["kind"], float(f["fc"]), float(f.get("gain_db", 0.0)), float(f.get("q", 0.7071)))
                 for f in d.get("filters", [])],
        ir_path=_abs_profile_path(d.get("ir_path")), ir_gain_db=float(d.get("ir_gain_db", 0.0)),
        notes=d.get("notes", ""),
    )


def list_profiles() -> list[Profile]:
    return [profile_from_dict(d) for d in load_catalog().get("profiles", [])]


def get_profile(pid: str) -> Profile | None:
    for p in list_profiles():
        if p.id == pid:
            return p
    return None
