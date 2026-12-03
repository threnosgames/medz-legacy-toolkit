# Örnek raporlar (SYNTHETIC)

`scan_example_synthetic.json` ve `scan_example_synthetic.csv` tamamen
sentetik sinyallerden üretilmiştir (`make_synthetic_example.py`). Gerçek
arşiv, cihaz veya kişi bilgisi içermez. Gerçek raporlar `reports/` klasörüne
yazılır ve gitignore kapsamındadır.

{
  "note": "SYNTHETIC EXAMPLE — veriler bu betik tarafından üretilen sentetik sinyallerden gelir; gerçek bir arşivi, cihazı veya kullanıcıyı temsiller.",
  "generator": "examples/make_synthetic_example.py",
  "files": [
    "examples/audio/synthetic_tone_441_16.wav",
    "examples/audio/synthetic_tone_96_24.wav",
    "examples/audio/synthetic_tone_alac.m4a"
  ],
  "row_count": 3
}
