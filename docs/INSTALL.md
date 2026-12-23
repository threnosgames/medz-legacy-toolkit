# Install and run (Windows)

## Requirements

| Requirement | Notes |
|---|---|
| Windows 10/11 x64 | The device-detection path uses PowerShell cmdlets (`Get-Disk`, `Get-Partition`, `Get-Volume`), so Linux/macOS are **not** supported for the device features. Audio analysis/conversion is plain Python and would work elsewhere if you adapt detection. |
| Python 3.11 | Tested with 3.11.18. `tkinter` must be included in the Python installation (check "tcl/tk and IDLE" in the Windows installer). |
| FFmpeg + ffprobe | **Not bundled.** Install FFmpeg and put it on `PATH`, or point the config at it. Tested with `ffmpeg version n9.0.1-11-ge47273f4d9-20260831` (includes libsoxr, used for high-quality resampling). |
| iOpenPod | Only needed for real device synchronisation. Install it separately from <https://github.com/TheRealSavi/iOpenPod>. This repository does not ship its binary. |

## Setup

```powershell
git clone https://github.com/threnosgames/medz-legacy-toolkit.git
cd medz-legacy-toolkit

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

copy config.example.json config.json      # edit the paths in it
$env:PYTHONPATH = "app"                  # lets Python find the medz package
.venv\Scripts\python -m medz.cli config    # prints config + FFmpeg status
```

`config.json` is gitignored: it may contain your personal paths, and the
application never assumes a device or backup location on your behalf.

### FFmpeg auto-discovery order

1. `MEDZ_FFMPEG` (full exe path) or `MEDZ_FFMPEG_DIR` environment variable
2. `ffmpeg_exe` / `ffmpeg_dir` in `config.json`
3. `ffmpeg` on `PATH`
4. Common Windows install locations (`C:\Program Files\FFmpeg\bin`, `C:\ffmpeg\bin`)

If nothing is found the app starts anyway, shows the problem in the status bar
and every conversion returns a clear "program bulunamadı" error instead of
silently doing nothing.

## Run

```powershell
.venv\Scripts\pythonw app\main.py        # GUI (no console window)
```

Or double-click `Baslat-MEDZ-Legacy-Toolkit.vbs` (launches the GUI relative to
the repository location, so it works wherever you clone it).

## CLI

```powershell
$env:PYTHONPATH = "app"                  # lets Python find the medz package
.venv\Scripts\python -m medz.cli config
.venv\Scripts\python -m medz.cli scan "D:/music" --deep --limit 50
.venv\Scripts\python -m medz.cli convert song.wav --profile reference --out output/reference
.venv\Scripts\python -m medz.cli compare song.wav output/reference/song.m4a
.venv\Scripts\python -m medz.cli abx output/pure/song.m4a output/reference/song.m4a
.venv\Scripts\python -m medz.cli profiles
.venv\Scripts\python -m medz.cli device
```

## Tests

```powershell
.venv\Scripts\python tests\acceptance.py
```

Runs fully synthetic tests — no device, no personal archive required. Tests that
need real hardware/archives are skipped unless you opt in:

```powershell
setx MEDZ_TEST_ARCHIVE "D:/backup/my-ipod"   # then restart the shell
.venv\Scripts\python tests\acceptance.py --real
```

Test output is written to `reports/` (gitignored) and may contain your real
paths — do not commit it.
