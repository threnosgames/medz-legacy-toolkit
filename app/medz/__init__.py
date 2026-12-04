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
"""MEDZ Legacy Toolkit — yerel, CPU tabanlı ses işleme paketi.

Alt modüller:
  config   — yollar, sabitler, sistem ölçümü
  audioio  — FFmpeg/ffprobe ham veri boru hattı
  analysis — kaynak zekâsı (LUFS, True Peak, spektrum, bütünlük, sınıflandırma)
  eq       — ATH-M40x profilleri, RBJ biquad PEQ, FIR convolution, tepki hesabı
  engine   — PURE / REFERENCE / PRECISION / SOUNDSTAGE dönüştürme zinciri
  quality  — PCM eşleşme, çıktı doğrulama, ABX çiftleri
  device   — iPod algılama, kapasite, yedek, iOpenPod
  cli      — komut satırı girişi
"""

__version__ = "1.0.0"
