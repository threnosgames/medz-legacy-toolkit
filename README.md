# MEDZ Legacy Toolkit

Open-source audio management and optimisation toolkit for legacy iPod devices.

An offline, local desktop app (GUI + CLI) that inspects your music archive,
measures it properly, applies headphone-calibration filters from public
measurement data, and prepares clean ALAC/M4A files for an old iPod — without
ever touching the device itself.

## What actually works (tested)

| Area | Status | Evidence |
|---|---|---|
| SOURCE LAB — scan FLAC/ALAC/WAV/AIFF/MP3/AAC | Works | codec, sample rate, bit depth, channels, duration, bitrate |
| Loudness/peak analysis | Works | EBU R128 LUFS-I + LRA, True Peak, clipped-sample counts, DR/PLR, spectral rolloff |
| Lossy vs lossless classification | Works | per-file reason string; lossy files are left alone by default |
| ACOUSTIC LAB — profile management | Works | AutoEq ATH-M40x PEQ + minimum-phase FIR catalog, verified/unverified flags, frequency-response plot |
| DSP ENGINE — 4 profiles | Works | PURE (bit-perfect), REFERENCE (PEQ), PRECISION (FIR convolution), SOUNDSTAGE (single calibration filter + crossfeed) |
| Output | Works | ALAC/M4A, stereo, 16-bit, 44.1 kHz target; album-common gain; True Peak ≤ −1 dBTP |
| QUALITY LAB | Works | PCM md5 bit-exactness, decode verification, metadata/cover preservation, level-matched ABX pairs |
| DEVICE MANAGER | Works read-only | iPod detection, real capacity, backup status, prepared-archive inventory, sync-fit preview, iOpenPod launcher |
| Device **writing** | Not implemented | deliberately delegated to iOpenPod |

Run the suite yourself: `python tests/acceptance.py` (fully synthetic — no
device or personal archive needed). Results are written to `reports/`, which is
gitignored.

## Supported devices and verified scope

* **Read-only detection is verified** for an Apple iPod (nano 5th generation) on
  Windows: drive letter, capacity/free space, music file count, `iTunesCDB` and
  `HashInfo` presence. Detection is generic — any Apple mass-storage iPod is
  listed.
* **Synchronisation is delegated to iOpenPod**, a separate GPL-3 program you
  install yourself. The nano 5G is supported there (`HASH72` checksum scheme);
  this toolkit neither signs nor writes the device database.
* Other iPod models: **untested** — not claimed as supported.

## Requirements

* Windows 10/11 x64 (device detection uses PowerShell `Get-Disk` /
  `Get-Partition` / `Get-Volume`).
* Python 3.11 with `tkinter`.
* External FFmpeg + ffprobe (not bundled). Tested with FFmpeg 9.0.1 incl. libsoxr.
* numpy, scipy, mutagen (`requirements.txt`).

Install/run details: [docs/INSTALL.md](docs/INSTALL.md).

## Quick start

```powershell
git clone https://github.com/threnosgames/medz-legacy-toolkit.git
cd medz-legacy-toolkit
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
copy config.example.json config.json     # set your FFmpeg path / backup folder
$env:PYTHONPATH = "app"                  # lets Python find the medz package
.venv\Scripts\python -m medz.cli config  # shows config + FFmpeg status
.venv\Scripts\pythonw app\main.py        # GUI, no console window
```

There are **no personal defaults**: nothing is assumed about your backup folder,
drive letters or FFmpeg location. `config.json` is gitignored.

## Safety model — read this before touching a device

* The app **never writes, deletes or syncs** to an iPod. `device.py` is read-only
  by design and its preview functions state that explicitly.
* **Back up the iPod first** and verify the backup. A failed sync on a legacy
  iPod can wipe the library because of the database checksum (see
  [docs/ipod-nano5g-signing.md](docs/ipod-nano5g-signing.md)).
* Do not hand-edit `iTunesCDB`, `iPod_Control`, `DCIM` or `Recordings`.
* In iOpenPod: review "Draft all changes" before syncing, disable automatic
  lossy→AAC conversion, and eject cleanly.
* Heavy conversions are gated by a free-RAM check (2 GiB minimum) so a big
  conversion cannot freeze your machine.

## Honest limitations

* Converting MP3/AAC to ALAC does **not** produce lossless audio. Only container
  and sample rate change. The app refuses to label such output as lossless.
* No listening test has been performed. Whether the calibration profiles sound
  better is your ear's decision — the app generates level-matched ABX files for
  exactly that purpose.
* The AutoEq profiles come from public measurement pipelines (Harman-style
  target). Their measurement accuracy is not re-verified here; the app applies
  a fixed headroom reduction instead of trusting the profile's preamp.
* FIR impulse responses are loaded at 16-bit (convolution runs in float64).

## Documentation

* [docs/INSTALL.md](docs/INSTALL.md) — install, FFmpeg discovery, CLI, tests
* [docs/dsp-and-measurement-notes.md](docs/dsp-and-measurement-notes.md) — the
  True Peak measurement trap, headroom policy, lossy-source policy
* [docs/ipod-nano5g-signing.md](docs/ipod-nano5g-signing.md) — HASH72 explained
  (interoperability notes, no device data)
* [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — component licenses
* [README_TR.md](README_TR.md) — Türkçe

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) (verbatim FSF text). Third-party
components keep their own licenses; obligations and hashes are recorded in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
`licenses/licenses.json`. Every source file carries a
`SPDX-License-Identifier: GPL-3.0-or-later` header. iOpenPod binaries are
**not** distributed here.

---

> MEDZ Legacy Toolkit is an independent, unofficial project and is not
> affiliated with, endorsed by, or sponsored by Apple Inc. Apple and iPod are
> trademarks of Apple Inc.
