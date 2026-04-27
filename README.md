# 🦅 Aquila: Otonom İHA Hedef Tespit ve SITL Simülasyonu

Bu proje, otonom insansız hava araçları için geliştirilmiş bir **Kapalı Çevrim (Software-In-The-Loop)** otonom kilitlenme ve takip sistemidir.

## 🚀 Sistem Mimarisi
* **Görüntü İşleme:** YOLOv11 (Özel sınıflandırma ve %5 alan kuralı ile "ENEMY_UAV" tespiti)
* **Karar Mekanizması (State Machine):** SEARCH, LOCKING, LOCKED ve RTL modları (4 saniyelik kilitlenme süresi).
* **Fiziksel Simülasyon:** Unity 3D (Aerodinamik hareket ve otonom gimbal/kamera takibi).
* **Haberleşme:** Asenkron UDP Socket haberleşmesi ve MAVLink telemetri altyapısı.

## ⚙️ Nasıl Çalışır?
1. Unity 3D, simülasyon ortamındaki kamera görüntüsünü UDP üzerinden Python'a (Yer İstasyonu) basar.
2. Python, gelen ham veriyi OpenCV ile çözer ve YOLOv11 modeliyle hedef taraması yapar.
3. Hedef bulunduğunda PID kontrolcüsü devreye girer ve hedefi vizörde tutmak için hesaplanan yönelim (Yaw/Pitch) komutlarını tekrar Unity'deki Gimbal'a gönderir.
4. Kilitlenme başarılı olduğunda yarışma/komuta sunucusuna JSON formatında POST isteği atılır.