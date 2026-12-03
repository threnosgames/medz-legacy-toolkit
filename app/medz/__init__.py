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
