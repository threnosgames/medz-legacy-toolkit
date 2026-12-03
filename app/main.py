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
