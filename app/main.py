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
"""MEDZ Legacy Toolkit — pencere girişi.

Doğrudan:  pythonw app\\main.py   (proje kökünden)
Başlatıcı: Baslat-MEDZ-Legacy-Toolkit.vbs (konsol penceresi açmaz)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from medz import config  # noqa: E402
from medz.ui import run  # noqa: E402

if __name__ == "__main__":
    config.ensure_dirs()
    run()
