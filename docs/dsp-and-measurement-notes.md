# DSP and measurement notes

## The FFmpeg True Peak trap (important if you touch the code)

While measuring True Peak with `astats`, the analysis chain silently dropped to
`s16` when `aresample` fed into it, clipping anything above 0 dBFS and reporting
`True_peak = 0.000` for files that actually peaked higher. Verbose logs
(`-v debug`) showed the intermediate format being reduced.

**Fix:** force double precision into the stats filter —

```
-af aresample=44100:resampler=soxr:precision=28:out_sample_fmt=dbl,astats=...
```

Any measurement pipeline that does not set `out_sample_fmt=dbl` can under-report
peaks and therefore can under-report clipping. Do not "simplify" that argument.

## Processing policy

* Float64 (`f64le`) is the working precision for decode → filter → encode.
* Correcting gain is a **single fixed gain**. No limiter, no compressor, no
  loudness normalisation, no upscaling.
* True Peak target for processed output: **≤ −1.0 dBFS**, with a 0.05 dB margin
  applied during gain calculation.
* Dither (TPDF) is applied only when bit depth is reduced or the signal was
  processed; a pure remux/bit-perfect copy gets none.
* PEQ and FIR are never applied together, and profile gain correction is applied
  exactly once.
* Album-common gain is used when converting a whole album, so relative track
  levels survive.

## Headroom, not trust

The shipped AutoEq ATH-M40x profile has a +17.6 dB low-shelf and a −5.6 dB
preamp, i.e. the chain peaks at roughly +12 dB before any music content. The
engine therefore applies a further fixed reduction (measured ≈ −9.6 dB on the
test signal) so the output lands below −1 dBTP. This is a fixed gain change, not
a dynamic process, and it does not alter the filter's frequency response.

A +12 dB low-frequency correction is aggressive. On some recordings it will
sound boomy. Whether it is an improvement can only be decided by listening —
that is exactly what the ABX pairs are for, and no listening test has been run
in this project.

## Lossy source policy

Converting MP3/AAC to ALAC does **not** create lossless audio; it only changes
the container and sample rate. By default:

* lossy sources are **left alone** (`ATLANDI`),
* if you explicitly ask for a processed copy of a lossy file, the output carries
  the warning "converting to ALAC does not produce losslessness" in its report
  and it is never labelled lossless.

Codec classification is done from `ffprobe` stream data and reported together
with the reason.

## Known limitations (as-is, not aspirational)

* Windows only for device detection (PowerShell cmdlets). No Linux/macOS path.
* FIR impulse responses are 16-bit when loaded (convolution itself is float64).
* No listening verification exists for any profile.
* The AutoEq measurement accuracy is taken from upstream, not re-measured here.
* Real-device behaviour beyond read-only inspection has not been exercised in
  this repository's test suite.
