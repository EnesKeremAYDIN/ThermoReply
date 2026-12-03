# ThermoReply: model, capacity and measured device results

Bu rapor, ThermoReply'in gerçek donanımda ölçülen mevcut modelini açıklar. Proje sürüm etiketi kullanmıyoruz. Test edilen birim Xiaomi LYWSD03MMC B1.4; ikinci B1.6 termometre stok yazılımıyla bırakıldı.

## Ne çalışıyor?

Termometrenin orijinal Telink mikrodenetleyicisi eğitilmiş ağın ağırlıklarını ve tüm çıkarım hesaplarını çalıştırıyor. Windows bilgisayar sınırlı Python benzeri girdiyi kompakt ID'lere dönüştürüp BLE ile gönderiyor; dönen karakter ID'lerini metne çeviriyor. Bilgisayar cevap üretmiyor, bulut kullanılmıyor ve cihaza ikinci bir MCU eklenmiyor.

Model beş kısa İngilizce sınıftan birini üretir: `looks fine`, `division by zero`, `accessing an empty list`, `index out of range`, `not sure`. Python kodunu yürütmez; genel sohbet veya kod güvenliği sistemi değildir.

## Ağ mimarisi ve boyutu

### İstek ve çıkarım akışı

Bilgisayar girdiyi hazırlar ve taşır; model çıkarımı termometrenin orijinal MCU'sunda yapılır:

```mermaid
flowchart LR
    INPUT["Kısa Python benzeri girdi"] --> HOST["Windows host<br/>Normalize et · token ID'lerine dönüştür"]
    HOST -->|"BLE: girdi ID'leri"| MCU["Termometrenin orijinal Telink MCU'su"]
    MCU --> MODEL["Embedding + GRU<br/>INT8 sabit noktalı çıkarım"]
    MODEL --> GEN["Yanıt karakter ID'lerini üret"]
    GEN -->|"BLE: yanıt ID'leri"| DECODE["Windows host<br/>ID'leri metne çevir ve göster"]
    classDef device fill:#eff6ff,stroke:#2563eb,stroke-width:2px,color:#172554
    class MCU,MODEL,GEN device
```

| Bileşen | Ölçüm |
| --- | ---: |
| Ağ | Tek katmanlı, karakter üreten GRU |
| Girdi sözlüğü / çıktı alfabesi | 360 / 127 ID |
| Embedding / gizli durum | 16 / 80 |
| Öğrenilebilir parametre | 39.567 |
| INT8 sabit model verisi | 41.404 bayt |
| Aktivasyon tabloları | 514 bayt |
| GRU recurrent çalışma alanı | 352 bayt |
| En uzun girdi | 192 token ID |
| En uzun yanıt | 40 karakter ID |

PyTorch eğitiminde FP32 ağırlıklar kullanılır; dışa aktarıcı sabit noktalı INT8 ağırlık ve tablolar üretir. Model her istekte sıfır recurrent durumla başlar. Önceden eğitilmiş LLM ağırlığı kullanılmıyor. Ayrıntılı tensör boyutları ve ölçümler [Model Card](Model-Card.md) içinde.

## Eğitim verisi ve değerlendirme

Görev; sentetik ve kısıtlı Python örüntülerinde sıfıra bölme, liste/indeks sınırları, güvenli karşılıklar ve sınırlı desteklenmeyen durumları içerir. Yeni tokenizer liste boyutunu, indeksi ve döngü sınırı farkını yapısal ID'lerle temsil ederek uzun örnekleri 192 tokenlık pencereye sığdırıyor. Veri etiketleyicisi yalnızca sınırlandırılmış örüntüleri kontrol eder; kullanıcı kodunu çalıştırmaz.

| Test kümesi | Sonuç | Uyarı |
| --- | ---: | --- |
| Dondurulmuş doğrulama | 2.015 / 2.018 | Model seçimine katıldı; kör son test değil |
| Yeni bileşimsel Windows denetimi | 166 / 173 | Sentetik, yeni bileşimler; küçük örneklem |
| Aynı testin fiziksel MCU sonucu | 166 / 173 | Cihazda 60 hatalı girdi içinde sıfır yanlış `looks fine` |
| Güvenli girdiler | 102 / 108 doğru | 6 yanlış alarm |
| Desteklenmeyen girdiler | 4 / 5 `not sure` | Bir kendinden emin yanlış yanıt |

Bu sayılar gerçek Python projelerindeki başarı oranı değildir. “Looks fine” cevabı kod onayı değildir. Model güven puanı üretmiyor; `not sure` de tüm bilinmeyenleri yakaladığı anlamına gelmiyor.

## MCU ve gerçek cihaz performansı

| Ölçüm | Sonuç |
| --- | ---: |
| MCU frekansı | 48 MHz |
| MCU hesap süresi, p50 / p95 | 3,12 / 3,48 saniye |
| BLE dahil host tur süresi, p50 / p95 | 4,06 / 5,06 saniye |
| Decode medyanı | 31,4 karakter ID/s |
| INT8 Windows/MCU ham token eşleşmesi | 193 / 193 istek |
| BLE teslim onayı | 193 / 193 istek |
| Protokol ve stres testleri | 44 / 44 geçti |
| Ölçülen en düşük dokunulmamış stack canary | 32.587 bayt |

193 çağrının 173'ü farklı test girdisi, 20'si tekrar isteğidir. Tekrarlar doğruluk örneklemine eklenmez; deterministik çıkarım ve aktarımı kontrol eder. Prefill süresi büyüyen sözlük ve uzun girdi nedeniyle arttı. Karakter ID/s, büyük LLM alt sözcük token/s değeriyle aynı ölçü değildir.

## Bellek ve kıyaslama

Tam OTA imajı 126.500 bayttır. Firmware linker çıktısı statik SRAM'i 31.845 bayt, bunun içindeki retention/cache bölümünü 30.464 bayt, ana stack kapasitesini 33.691 bayt olarak bildirir. En düşük gözlenen kullanılmamış canary 32.587 bayttır. Bu ölçümlerden toplam boş RAM ya da pil ömrü yüzdesi çıkarmıyoruz.

Kart belgesi Telink TLSR8251F512ET24'ü belirtir; Telink'in genel TLSR8251 sayfası 32 KB SRAM, upstream kart belgeleri ise 64 KiB SRAM bildirir. Çip işareti fiziksel olarak okunmadı, bellek iddiaları çelişkili; bu yüzden boş RAM yüzdesi vermek yanıltıcı olur. [Upstream kart dokümanı](https://github.com/pvvx/ATC_MiThermometer#chipset-lywsd03mmc) · [Telink ailesi](https://www.telink-semi.com/products/bluetooth-le/tlsr825x).

39.567 parametreli ThermoReply ile GPT-3'ün yayımlanmış 175 milyar parametresi arasında yaklaşık 4,4 milyon kat sayı farkı vardır. Bu, yetenek farkını tek başına ölçmez: ThermoReply beş sınıfa yönelik küçük sentetik görev öğrenirken geniş dil modelleri çok daha geniş veri ve hedeflerle eğitilir. İlk ChatGPT duyurusu GPT-3.5 tabanlı olduğunu söyledi, parametre sayısını açıklamadı. Bu nedenle ChatGPT için sayı veya sunucu RAM'i tahmin etmiyoruz. [GPT-3 makalesi](https://arxiv.org/abs/2005.14165) · [ChatGPT duyurusu](https://openai.com/index/chatgpt/).

## Ekran, bağlantı ve riskler

Termometrenin ekranı beklerken sıcaklık ve nemi gösterir. AI isteği kabul edildiği andan BLE cevap teslim onayına kadar Auto modda `999 / 99` gösterir ve sonra normal ölçümlere döner. Cevabın İngilizce metni segment LCD'de değil, host panelde görünür. Panel yereldir; `127.0.0.1:8765` adresinde çalışır ve çıkarım yapmaz.

Tek fiziksel B1.4 cihaz test edildi. B1.6 cihaz değiştirilmedi. Stok Xiaomi firmware'ine dönüp aynı genişletilmiş AI imajını yeniden yükleme döngüsü bu güncellemeden sonra tekrarlanmadı. Arşivlenmiş Xiaomi uygulama OTA'sı tam flash veya eşleştirme anahtarı yedeği değildir. Uzun süreli pil/akım, RF menzili ve üretim güvenilirliği test edilmedi. Yanlış ama kendinden emin tanılar mümkündür.

## Kanıt dosyaları

- [Model ve panel değerlendirme özeti](../artifacts/model-evaluation.json)
- [173 gerçek cihaz yanıtı ve MCU telemetrisi](../artifacts/device-audit-compositional.json)
- [Sınır, protokol, fuzz, iptal ve reconnect testleri](../artifacts/device-validation-expanded.json)
- [Firmware imaj manifesti](../artifacts/firmware/thermoreply_48mhz.manifest.json)
- [Eğitim ve değerlendirme yöntemi](Training-and-Evaluation.md)
