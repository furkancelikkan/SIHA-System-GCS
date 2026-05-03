![Build Status](https://img.shields.io/github/actions/workflow/status/KullaniciAdin/RepoAdin/main.yml?branch=main)
![Tests](https://img.shields.io/badge/tests-10%2F10%20passed-brightgreen)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)
![Architecture](https://img.shields.io/badge/architecture-modular-orange)



AQUILA Tactical Suite - GCS Framework
AQUILA, Savaşan İHA operasyonları için geliştirilmiş, yüksek güvenilirlikli ve modüler mimariye sahip bir Yer Kontrol İstasyonu (YKİ) yazılımıdır. Proje, sadece bir arayüz olmanın ötesinde; otonom karar destek mekanizmaları ve gelişmiş test altyapısı ile donatılmış bir harekat merkezidir.

🛠 Mühendislik Disiplini ve Mimari
Proje, modern yazılım mühendisliği prensipleri doğrultusunda Modüler Mimari (Separation of Concerns) esasıyla yeniden yapılandırılmıştır:

Logic Layer: Navigasyon ve HSS sakınma algoritmaları, UI katmanından tamamen izole edilerek "Saf Python" (Pure Logic) olarak geliştirilmiştir.

Offline-Ready GIS: Harita katmanı (Leaflet), saha operasyonlarındaki internet kısıtları göz önüne alınarak tamamen yerelleştirilmiş (vendor-specific) ve çevrimdışı çalışmaya uygun hale getirilmiştir.

Configuration Management: Tüm sistem parametreleri merkezi bir config.py ve ortam değişkenleri (Environment Variables) üzerinden yönetilmektedir.

🛡 Güvenlik ve Kararlılık (Fail-Safe)
Unit Testing: Kritik yol planlama ve MAVLink veri paketleme algoritmaları, Pytest altyapısı ile farklı uç senaryolar (Edge Cases) altında test edilmektedir. (Guncel: 10/10 Başarılı Test).

MAVLink Mocking: Geliştirme süreçleri, fiziksel donanıma ihtiyaç duymadan MAVLink haberleşmesini simüle eden gelişmiş bir Mocking katmanı ile yürütülmektedir.

Thread Resilience: Telemetri ve video işleme süreçleri, birbirinden bağımsız iş parçacıklarında (Multi-threading) fail-safe mekanizmaları ile korunarak sistem kilitlenmelerinin önüne geçilmiştir.

🤖 CI/CD Hattı ve Kalite Standartları
GitHub Actions: Her "push" ve "pull request" işleminde otomatik test ve linting süreçleri çalıştırılmaktadır.

Statik Analiz: Kod kalitesi; Ruff (linting/formatting) ve Mypy (static type checking) araçları ile endüstriyel standartlarda tutulmaktadır.

Automated Logging: Sistemdeki tüm kritik olaylar, hata analizi için zaman damgalı ve rotasyonlu log dosyaları ile kayıt altına alınmaktadır.
