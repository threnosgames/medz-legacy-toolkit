# MEDZ Legacy Toolkit (Türkçe)

Eski iPod cihazları için açık kaynak ses yönetim ve optimizasyon aracı.

Yerel, çevrimdışı bir masaüstü uygulaması (arayüz + komut satırı): müzik
arşivini inceler, doğru ölçüm yapar, halka açık ölçüm verilerinden kulaklık
kalibrasyon filtreleri uygular ve eski iPod için temiz ALAC/M4A dosyaları
hazırlar. Cihazın kendisine **asla** dokunmaz.

## Gerçekte çalışan özellikler (test edildi)

| Bölüm | Durum | Kanıt |
|---|---|---|
| SOURCE LAB — FLAC/ALAC/WAV/AIFF/MP3/AAC tarama | Çalışıyor | codec, örnekleme hızı, bit derinliği, kanal, süre, bitrate |
| Ses seviyesi / tepe analizi | Çalışıyor | EBU R128 LUFS-I + LRA, True Peak, kırık örnek sayısı, DR/PLR, spektral düşüş |
| Kayıplı / kayıpsız ayrımı | Çalışıyor | dosya başına gerekçe; kayıplı dosyalar varsayılan olarak olduğu gibi bırakılır |
| ACOUSTIC LAB — profil yönetimi | Çalışıyor | AutoEq ATH-M40x PEQ + minimum-phase FIR kataloğu, doğrulanmış/doğrulanamamış işareti, frekans tepkisi grafiği |
| DSP ENGINE — 4 profil | Çalışıyor | PURE (bit-perfect), REFERENCE (PEQ), PRECISION (FIR convolution), SOUNDSTAGE (tek kalibrasyon filtresi + crossfeed) |
| Çıktı | Çalışıyor | ALAC/M4A, stereo, 16-bit, 44.1 kHz hedef; albüm-ortak gain; True Peak ≤ −1 dBTP |
| QUALITY LAB | Çalışıyor | PCM md5 birebirlik, decode doğrulama, metadata/kapak koruması, seviye eşlenmiş ABX çiftleri |
| DEVICE MANAGER | Salt okunur çalışıyor | iPod algılama, gerçek kapasite, yedek durumu, hazırlanan arşiv envanteri, sığma önizlemesi, iOpenPod başlatıcı |
| Cihaza **yazma** | Uygulanmadı | bilinçli olarak iOpenPod'a devredildi |

Testleri kendin koş: `python tests/acceptance.py` (tamamen sentetik — cihaz veya
kişisel arşiv gerekmez). Sonuçlar `reports/` klasörüne yazılır ve bu klasör
gitignore'dadır.

## Desteklenen cihazlar ve doğrulanan kapsam

* **Salt okunur algılama** bir Apple iPod (nano 5. nesil) üzerinde Windows'ta
  doğrulandı: sürücü harfi, kapasite/boş alan, müzik dosyası sayısı, `iTunesCDB`
  ve `HashInfo` varlığı. Algılama geneldir — herhangi bir Apple iPod listelenir.
* **Senkronizasyon iOpenPod'a devredilir**; kendin indirip kurduğun ayrı bir
  GPL-3 programdır. Nano 5G orada desteklenir (`HASH72`); bu araç ne imza üretir
  ne de cihaz veritabanına yazar.
* Diğer iPod modelleri: **test edilmedi** — destekleniyor diye gösterilmez.

## Gereksinimler

* Windows 10/11 x64 (cihaz algılama PowerShell `Get-Disk` / `Get-Partition` /
  `Get-Volume` cmdlet'lerini kullanır).
* Python 3.11 ve `tkinter`.
* Harici FFmpeg + ffprobe (depoya gömülmez). FFmpeg 9.0.1 (libsoxr dahil) ile
  test edildi.
* numpy, scipy, mutagen (`requirements.txt`).

Kur ayrıntıları: [docs/INSTALL.md](docs/INSTALL.md).

## Hızlı başlama

```powershell
git clone https://github.com/threnosgames/medz-legacy-toolkit.git
cd medz-legacy-toolkit
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
copy config.example.json config.json     # FFmpeg yolu ve yedek klasörünü yaz
$env:PYTHONPATH = "app"                  # Python medz paketini bulsun
.venv\Scripts\python -m medz.cli config  # yapılandırma + FFmpeg durumu
.venv\Scripts\pythonw app\main.py        # arayüz, konsol penceresi yok
```

**Kişisel varsayılan yoktur:** yedek klasörün, sürücü harflerin veya FFmpeg
yolun hakkında hiçbir şey varsayılmaz. `config.json` gitignore'dadır.

## Güvenlik modeli — cihaza dokunmadan önce oku

* Uygulama iPod'a **yazmaz, silmez, senkronizasyon yapmaz**. `device.py` tasarım
  gereği salt okunurdur ve önizleme fonksiyonları bunu açıkça yazar.
* **Önce iPod'un tam yedeğini al** ve yedeği doğrula. Eski bir iPod'da bozulan
  senkronizasyon, veritabanı sağlama toplamı (checksum) nedeniyle kütüphaneyi
  yok edebilir: [docs/ipod-nano5g-signing.md](docs/ipod-nano5g-signing.md).
* `iTunesCDB`, `iPod_Control`, `DCIM` ve `Recordings` klasörlerini elle
  düzenleme veya silme.
* iOpenPod'da: senkronize etmeden önce "Draft all changes" önizlemesini incele,
  otomatik kayıplı→AAC dönüşümünü kapat, çıkarmayı temiz yap.
* Ağır dönüştürmeler serbest RAM kapısıyla engellenir (2 GiB alt sınır) ki büyük
  bir iş bilgisayarını kilitlemesin.

## Dürüst sınırlamalar

* MP3/AAC'yi ALAC'a dönüştürmek **kayıpsızlık üretmez**. Yalnızca konteyner ve
  örnekleme hızı değişir. Uygulama böyle bir çıktıyı kayıpsız diye
  etiketlemeyi reddeder.
* Kulakla dinleme testi yapılmadı. Kalibrasyon profillerinin iyi duyulup
  duyulmadığı senin kulağının kararıdır — uygulama tam bu iş için seviye
  eşlenmiş ABX dosyaları üretir.
* AutoEq profilleri halka açık ölçüm hatlarından gelir (Harman tarzı hedef).
  Ölçüm doğruluğu burada yeniden doğrulanmadı; uygulama profil preamp'ına
  güvenmek yerine sabit bir headroom azaltması uygular.
* FIR dürtü yanıtları 16-bit yüklenir (convolution float64 çalışır).

## Dokümantasyon

* [docs/INSTALL.md](docs/INSTALL.md) — kurulum, FFmpeg keşfi, CLI, testler
* [docs/dsp-and-measurement-notes.md](docs/dsp-and-measurement-notes.md) —
  True Peak ölçüm tuzağı, headroom politikası, kayıplı kaynak politikası
* [docs/ipod-nano5g-signing.md](docs/ipod-nano5g-signing.md) — HASH72 açıklaması
  (birlikte çalışabilirlik notları, cihaz verisi yok)
* [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — üçüncü taraf lisansları

## Lisans

GPL-3.0-or-later. Bkz. [LICENSE](LICENSE) (birebir FSF metni). Üçüncü taraf
bileşenler kendi lisanslarını korur; yükümlülükler ve sha256 kayıtları
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) ve `licenses/licenses.json`
içindedir. Her kaynak dosya `SPDX-License-Identifier: GPL-3.0-or-later` başlığı
taşır. iOpenPod binary'leri burada dağıtılmaz.

---

> MEDZ Legacy Toolkit bağımsız ve resmî olmayan bir projedir; Apple Inc. ile
> bağlantılı, onaylanmış veya sponsorlu değildir. Apple ve iPod, Apple Inc.'in
> ticari markalarıdır.
