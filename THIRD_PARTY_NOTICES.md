# Third-party notices — MEDZ Legacy Toolkit

The project itself is licensed **GPL-3.0-or-later** (see `LICENSE`). Every
third-party component keeps its own license; obligations are summarised below
and the license texts are kept in `licenses/`.

| Component | Version | License | Source | How this project uses it | Obligation handled |
|---|---|---|---|---|---|
| NumPy | 2.4.6 | BSD-3-Clause | https://github.com/numpy/numpy | imported library (DSP arrays) | `licenses/numpy_LICENSE.txt` shipped |
| SciPy | 1.17.1 | BSD-3-Clause | https://github.com/scipy/scipy | imported library (filter design, FFT, resampling) | `licenses/scipy_LICENSE.txt` shipped |
| Mutagen | 1.48.1 | GPL-2.0-or-later | https://github.com/quodlibet/mutagen | imported library (audio metadata + album art) | Copyleft: whole project is GPL-3.0-or-later, which Mutagen's "or later" clause permits. Full source distributed with the program. `licenses/mutagen_COPYING.txt` shipped |
| AutoEq | master (profiles) | MIT | https://github.com/jaakkopasanen/AutoEq | ATH-M40x EQ/FIR profile files in `profiles/` | MIT notice shipped (`licenses/AutoEq_LICENSE.txt`); attribution in `profiles/autoeq_README.md` |
| FFmpeg / ffprobe | 9.0.1 (build string in `docs/`) | LGPL-3.0 or GPL-3.0 depending on the user's build | https://ffmpeg.org | **External process only.** Not bundled, not modified, not linked | No distribution obligation for FFmpeg from this repo; users install their own build |
| iOpenPod | 2.1.4 | GPL-3.0-only | https://github.com/TheRealSavi/iOpenPod | **Separate program launched by the user.** No code copied, no fork, no linking | Binary **is not shipped here** (see `.gitignore`). Users obtain it from its own repository, which also carries the source |
| Python + tkinter | 3.11 | PSF | https://python.org | runtime + GUI | Not distributed here |

## Profile data provenance and limits

`profiles/Audio-Technica ATH-M40x.*` files are the AutoEq repository's outputs
for the ATH-M40x, generated against a Harman-style target curve. Underlying
measurement data is attributed in `profiles/autoeq_README.md`.

Verified in this project (code level, not acoustic truth):

* the files parse correctly and the SHA-256 values recorded in
  `licenses/licenses.json` match,
* applying them in the DSP chain produces output ≤ −1 dBTP without clipping,
  and PEQ/FIR are never applied together.

**Not** verified: the absolute accuracy of the underlying headphone
measurement, and any perceived improvement. Listening verification has not been
performed. The AutoEq preamp (`−5.6 dB`) does not cover the chain's peak gain
(17.6 dB low-shelf), so the engine applies an additional fixed headroom
reduction instead of a limiter.

## No Apple code, no DRM circumvention

* No Apple source code, headers or proprietary assets are included.
* The project does not decrypt, forge, bypass or modify any protection or DRM
  mechanism. It does not write to the device: `device.py` is read-only and
  `docs/ipod-nano5g-signing.md` documents the format for interoperability
  understanding only.
* Actual synchronisation is performed by iOpenPod, a separate GPL-3 program the
  user installs and controls.
