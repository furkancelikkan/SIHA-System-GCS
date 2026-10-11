![CI](https://img.shields.io/github/actions/workflow/status/furkancelikkan/Aquila-SIHA-System/main.yml?branch=main&label=CI)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)



AQUILA Tactical Suite - GCS Framework
AQUILA, Savaşan İHA operasyonları için geliştirilmiş, yüksek güvenilirlikli ve modüler mimariye sahip bir Yer Kontrol İstasyonu (YKİ) yazılımıdır. Proje, sadece bir arayüz olmanın ötesinde; otonom karar destek mekanizmaları ve gelişmiş test altyapısı ile donatılmış bir harekat merkezidir.

🛠 Mühendislik Disiplini ve Mimari
Proje, modern yazılım mühendisliği prensipleri doğrultusunda Modüler Mimari (Separation of Concerns) esasıyla yeniden yapılandırılmıştır:

Logic Layer: Navigasyon ve HSS sakınma algoritmaları, UI katmanından tamamen izole edilerek "Saf Python" (Pure Logic) olarak geliştirilmiştir.

Offline-Ready GIS: Harita katmanı (Leaflet), saha operasyonlarındaki internet kısıtları göz önüne alınarak tamamen yerelleştirilmiş (vendor-specific) ve çevrimdışı çalışmaya uygun hale getirilmiştir.

Configuration Management: Tüm sistem parametreleri merkezi bir config.py ve ortam değişkenleri (Environment Variables) üzerinden yönetilmektedir.

🛡 Güvenlik ve Kararlılık (Fail-Safe)
Unit Testing: Kritik yol planlama ve MAVLink veri paketleme algoritmaları, Pytest altyapısı ile farklı uç senaryolar (Edge Cases) altında test edilmektedir.

MAVLink Mocking: Geliştirme süreçleri, fiziksel donanıma ihtiyaç duymadan MAVLink haberleşmesini simüle eden gelişmiş bir Mocking katmanı ile yürütülmektedir.

Thread Resilience: Telemetri ve video işleme süreçleri, birbirinden bağımsız iş parçacıklarında (Multi-threading) fail-safe mekanizmaları ile korunarak sistem kilitlenmelerinin önüne geçilmiştir.

🤖 CI/CD Hattı ve Kalite Standartları
GitHub Actions: Her "push" ve "pull request" işleminde otomatik test ve linting süreçleri çalıştırılmaktadır.

Statik Analiz: Kod kalitesi; Ruff (linting/formatting) ve Mypy (static type checking) araçları ile endüstriyel standartlarda tutulmaktadır.

Automated Logging: Sistemdeki tüm kritik olaylar, hata analizi için zaman damgalı ve rotasyonlu log dosyaları ile kayıt altına alınmaktadır.


## Yarışma sunucusu bağlantısı

Sunucu istemcisi `CompetitionManager.py` + `competition_protocol.py`, «SIHA Haberleşme Dokümanı 2026» ile birebir uyumludur
(giriş `kadi`/`sifre`, saat objesi, 1–2 Hz telemetri, `konumBilgileri` ile rakip konumları, kilitlenme / kamikaze / QR / HSS).
Kimlik bilgileri koda yazılmaz, ortam değişkeninden verilir:

| Değişken | Açıklama |
|---|---|
| `AQUILA_API_BASE_URL` | Sunucu adresi (ör. `http://127.0.0.25:5000`) |
| `AQUILA_API_USER`, `AQUILA_API_PASS` | Takıma verilen kullanıcı adı / şifre |
| `AQUILA_TEAM_NUMBER` | (Opsiyonel) Girişte dönen takım numarası yerine |
| `AQUILA_MAVLINK_SIM` | `1` → `main.py` rastgele telemetri üretir (sunucuya gönderilmez) |

### Donanımsız test: sahte yarışma sunucusu

```powershell
python tools/mock_competition_server.py --port 5000 --hss
# ikinci terminal
$env:AQUILA_API_BASE_URL="http://127.0.0.1:5000"; $env:AQUILA_API_USER="aquila"; $env:AQUILA_API_PASS="aquila"
python gui_main.py
```

Sahte sunucu dokümandaki kuralları uygular: oturumsuz istek 401, 2 Hz üstü telemetri 400, aralık dışı alan 400,
cevapta dairesel uçan iki rakip İHA. Aynı sunucu `tests/test_competition_manager.py` içinde de kullanılır.
