# ThermoReply

**Xiaomi termometrenin kendi mikrodenetleyicisinde çalışan eğitilmiş bir sinir ağı.**

[English](README.md) · [Türkçe](README.tr.md) · [Model kartı](docs/Model-Card.md) · [Eğitim ve değerlendirme](docs/Training-and-Evaluation.md) · [Kurtarma](docs/Recovery.md)

> [!IMPORTANT]
> ThermoReply küçük ve deneysel bir Python tanılama modelidir; genel sohbet botu, Python yorumlayıcısı veya kod onay aracı değildir. Eğitilmiş GRU ağı termometrenin orijinal MCU'sunda çalışır ve yanlış cevap verebilir.

## Fikir

Kısa bir Python kodunu Bluetooth ile termometreye gönder. Windows bilgisayar kodu kompakt token ID'lerine dönüştürüp BLE üzerinden iletir. Termometrenin Telink mikrodenetleyicisi eğitilmiş sinir ağını çalıştırır ve cevap karakterlerinin ID'lerini üretir. Bilgisayar yalnızca dönen ID'leri metne çevirip gösterir.

~~~console
> python ble_client.py --address YOUR_MAC --known-address "result = total / 0"
division by zero
~~~

Model beş kısa İngilizce tanıdan birini üretir: **looks fine**, **division by zero**, **accessing an empty list**, **index out of range** veya **not sure**. Sınırlı sentetik örüntüleri öğrenir; Python kodunu çalıştırmaz. **looks fine**, kodun güvenli veya doğru olduğunu kanıtlamaz.

Eğitilmiş ağırlıklar, embedding erişimi, recurrent hesaplar, çıktı skorlaması ve karakter üretimi termometrede yapılır. Bulut, bilgisayarda inference, ikinci işlemci veya harici RAM yoktur. Bilgisayar BLE üzerinden girdi ve çıktı taşır. Orijinal LCD beklerken sıcaklık/nem, kabul edilen bir istek çalışıp teslim edilirken `999 / 99` gösterir.

### Model ailesi

ThermoReply, tekrarlayan sinir ağı mimarisi olan, belirli bir göreve uyarlanmış GRU kullanır:

```mermaid
flowchart LR
    AI["Yapay zekâ"] --> ML["Makine öğrenmesi"]
    ML --> NN["Yapay sinir ağları"]
    NN --> RNN["Tekrarlayan sinir ağları"]
    RNN --> GRU["GRU"]
    GRU --> TR["ThermoReply<br/>Tek katmanlı karakter üretici<br/>39.567 parametre · beş tanı yanıtı"]
    classDef focus fill:#fbbf24,stroke:#92400e,stroke-width:3px,color:#1c1917,font-weight:bold
    class GRU focus
```

## Donanım ve model

| Öğe | Ölçülen yapılandırma |
| --- | --- |
| Tüketici ürünü | Xiaomi Mi Temperature and Humidity Monitor 2, LYWSD03MMC, B1.4 donanım revizyonu |
| Orijinal MCU | Telink TLSR8251 ailesi; kart belgesi TLSR8251F512ET24 olarak tanımlıyor |
| MCU frekansı | 48 MHz |
| Ağ | PyTorch ile eğitilmiş tek katmanlı karakter üreten GRU; bu checkpoint'in başlangıç ağırlığı kaydedilmemiş |
| Eğitilebilir parametre | 39.567 |
| Girdi sözlüğü / çıktı alfabesi | 360 kompakt girdi ID'si / 127 çıktı ID'si |
| Embedding / gizli durum | 16 / 80 değer |
| Girdi sınırı | 192 token ID'si |
| Sabit INT8 model verisi | 41.404 B ve 514 B aktivasyon tablosu |
| GRU çalışma alanı | 352 B; toplam cihaz RAM'i değildir |
| OTA firmware imajı | 126.500 B |

Fiziksel çip üzerindeki işaret okunmadı. Üst kart belgesi 64 KiB SRAM, Telink'in genel ürün tablosu ise 32 KB bildiriyor. Linker ve stack-canary ölçümlerini veriyoruz; boş RAM yüzdesi iddia etmiyoruz. [Model kartı](docs/Model-Card.md#hardware-and-memory).

## Eğitim ve ölçülen kalite

Model, üretilmiş etiketli Python kodları üzerinde PyTorch ile eğitildi. Paketteki checkpoint 54.851 eğitim örneği, 43 seed değeri ve 1. epoch bilgisini içeriyor; ancak başlangıç checkpoint'i kullanılıp kullanılmadığını kaydetmiyor. Harici bir ön-eğitimli LLM ağırlığı kullanıldığı belgelenmemiş. Görev, belirli aritmetik ve liste erişim örüntülerini, güvenli karşılıklarını ve desteklenmeyen girdileri kapsıyor. Sohbet belleği veya genel bilgi yok.

| Değerlendirme | Sonuç | Anlamı |
| --- | ---: | --- |
| Dondurulmuş doğrulama | 2.015 / 2.018 doğru cevap | Model seçimi için kullanıldı; kör son benchmark değil |
| Yeni bileşimsel test, Windows INT8 | 166 / 173 (%95,95) | Eğitim girdileriyle tam eşleşmeyen yeni birleşimler |
| Aynı 173 örnek, fiziksel MCU | 166 / 173 (%95,95) | Host simülasyonu değil, cihazdaki sonuç |
| Cihaz testindeki hatalı kodlar | 60 örnekte sıfır yanlış “looks fine” | Dar test kümesi; güvenlik garantisi değildir |
| Güvenli kodlar | 108 örnekte 6 yanlış alarm | Geçerli kodu hatalı işaretleyebilir |
| Desteklenmeyen kodlar | 5 örneğin 4'ünde doğru abstain | Çok küçük örnek; açık dünya tanıma başarısı sayılmaz |

Bileşimsel test uzun liste/indeks birleşimlerini, aritmetiği ve desteklenmeyen girdileri içerir. Sentetik ve küçüktür; sonucu her Python koduna genelleyemeyiz. Eğitim yöntemi ve denetim ayrıntıları [Eğitim ve değerlendirme](docs/Training-and-Evaluation.md) belgesinde.

## Fiziksel cihaz performansı

| LYWSD03MMC B1.4 ölçümü | Sonuç |
| --- | ---: |
| Cihaz/Windows INT8 ham token eşleşmesi | 193 / 193 istek |
| BLE teslim onayı | 193 / 193 istek |
| MCU hesaplama süresi, medyan / p95 | 3,12 sn / 3,48 sn |
| Tam host tur süresi, medyan / p95 | 4,06 sn / 5,06 sn; BLE ve zamanlayıcı payı dahil |
| Üretilen çıktı hızı, medyan | 31,4 karakter ID/sn |
| Gözlenen en düşük dokunulmamış stack-canary alanı | 32.587 B |
| Protokol, sınır, hatalı girdi, fuzz, iptal ve yeniden bağlanma | 44 / 44 kontrol |
| Yerel panel donanım senaryosu | 25 / 25 |

Daha uzun prefill; genişleyen sözlük, büyüyen GRU ve daha uzun girdi penceresinin maliyetidir. “Karakter ID/sn”, büyük dil modellerindeki alt sözcük token/sn ile karşılaştırılamaz. Tüm yanıtlar ve ölçümler [cihaz denetiminde](artifacts/device-audit-compositional.json); protokol sonuçları [donanım doğrulamasında](artifacts/device-validation-expanded.json).

## Ekran ve yerel panel

Beklerken LCD termometre işlevini sürdürür. Auto ekran modu, istek kabul edildiği andan çıkarım, cevap aktarımı ve teslim onayına kadar `999 / 99` gösterir; ardından sensör değerlerine döner. LCD denetleyici tamponu otomatik kontrol edildi. [İki termometreli fiziksel demoyu izle](https://raw.githubusercontent.com/EnesKeremAYDIN/ThermoReply/main/docs/assets/ThermoReply-Demo.mp4).

İsteğe bağlı [yerel web paneli](docs/Web-Panel.md), Windows bilgisayarda `http://127.0.0.1:8765` adresinde çalışır. Sensörleri, BLE durumunu, istek aşamalarını, token sayılarını, cihaz hesap sürelerini, model boyutlarını, oturum istatistiklerini ve tanılamayı gösterir. Bir BLE kumandası ve panelidir; inference sunucusu değildir.

## Çalıştırma ve yeniden üretme

Depoda PyTorch eğitim kodu, tokenizer, INT8 dışa aktarıcı, C referans runtime'ı, Telink firmware bağlantısı, Windows BLE istemcisi, testler ve ham değerlendirme kayıtları bulunur. [Windows kurulumu](docs/Training-and-Evaluation.md#reproduce-on-windows), [BLE protokolü](docs/BLE-Protocol.md) ve firmware yazmadan önce [kurtarma talimatlarını](docs/Recovery.md) oku.

~~~powershell
python -m venv .venv-ble
./.venv-ble/Scripts/python.exe -m pip install -r requirements-ble.txt
./Start-Panel.ps1
~~~

Yerel paneli açıp BLE adresiyle termometreye bağlan. Komut satırından doğrudan istek için:

~~~powershell
./.venv-ble/Scripts/python.exe ble_client.py --address "YOUR_MAC" --known-address "result = total / 0"
~~~

Model isteği göndermeden yalnızca cihaz bilgisi ve bağlantıyı kontrol etmek için `./.venv-ble/Scripts/python.exe ble_client.py --address "YOUR_MAC" --known-address --info` kullan.

Aynı anda yalnızca tek BLE istemcisi kullan. Panel ve komut satırı istemcisi termometreyi eşzamanlı yönetmemelidir.

## Küçük modeller ve beklenmedik cihazlar

| Proje | İlginç yanı |
| --- | --- |
| [UCraft-BL602](https://github.com/vimpop/UCraft-bl602) | Akıllı ampul MCU'sunda Minecraft sunucusu |
| [DMC100-Doom](https://github.com/ArturBieniek4/DMC100-Doom) | Pense ampermetresinde DOOM |
| [Linux/4004](https://dmitry.gr/?proj=35.+Linux4004&r=05.Projects) | 1971 Intel 4004 sisteminde MIPS emülatörü üzerinden Debian/Linux |
| [eZ80-ai](https://github.com/tornadus/ez80ai) | Hesap makinesinde küçük sohbet modeli |
| [TinyGRU-ESP32](https://github.com/Aziz-Marnissi/tinyGRU-esp32) | Mikrodenetleyicide GRU tabanlı metin komutu tanıma |
| [TinyWorldFormer](https://github.com/SheepSeb/tinyworldformer) | Pico 2 W üzerinde öğrenilmiş oyun dünyası ve ajan |

Bunlar ilham ve bağlam içindir; bağımlılık veya eşdeğer benchmark değildir.

## Sınırlar ve cihaz durumu

- Fiziksel doğrulama yalnızca bir LYWSD03MMC B1.4 üzerinde yapıldı. İkinci termometre (B1.6) stok firmware ile, değiştirilmeden duruyor.
- Model, sentetik Python örüntülerini sınıflandıran dar bir ağdır; sohbet LLM'i veya yorumlayıcı değildir. Kendinden emin biçimde hata yapabilir.
- Uzun dönem pil, akım, RF menzili, sensör kalibrasyonu veya üretim güvenilirliği araştırması yapılmadı.
- Stok firmware'e dönüp aynı AI imajını yeniden yükleme önceki bir derlemede test edildi. Genişletilmiş model yüklendikten sonra bu döngü henüz tekrarlanmadı. Arşivlenmiş stok uygulama dosyası tüm flash/anahtar yedeği değildir; [kurtarma sınırlarını](docs/Recovery.md) oku.
- Fiziksel LCD'nin kamera kaydı [demo videosunda](https://raw.githubusercontent.com/EnesKeremAYDIN/ThermoReply/main/docs/assets/ThermoReply-Demo.mp4) görülebilir.

Inference ve değerlendirme yereldir. Bilgisayar token ID'lerini hazırlar ve taşır; sinir ağı hesabını termometre yapar.
