# Değişiklik günlüğü

## 0.3.0

- `denetle --bicim github` ile PR satır bildirimleri ve `--bicim json` ile makine okunur sonuç. GitHub Action, denetimde GitHub biçimini varsayılan olarak kullanır.
- `ekle --yer DOSYA:SATIR` ile Python ve Rust dosyalarında işaret ekleme ve kayıt açma. JS/TS dosyalarında veya hemen üst satır yalnızca yorum içeriyorsa elle ekleme gerekir. Rust’ta blok yorumu kapanışı da sayılır, `///` ve `//!` belge yorumları hariçtir.
- `simdilik` pre-commit hook’u normal commit sırasında sahnelenen içeriği ve izlenmeyen dosyaları tarar. Elle çalıştırılan komut sahnelenmemiş değişiklikleri de görür.

## 0.2.0

- Sahipsiz susturmalar için türler, tür filtreleri ve tür başına sayılar.
- Depo kökünde `simdilik.toml` ile yol ve tür seçimi. Her derinlikte `node_modules` varsayılan olarak kapsam dışı.
- PR denetiminde taramayı daraltan yeni ayarlar için bilgi satırları.
- Python, JS/TS ve Rust’ta ek susturma biçimleri ve çok satırlı pytest ifadelerinde daha açıklayıcı liste metni.

## 0.1.0

- Geçici susturmalar için kayıt açma, uzatma ve kapatma.
- Python, JS/TS ve Rust kaynaklarında işaret ve susturma taraması.
- PR denetimi, günlük bitiş kontrolü, sahipsiz susturma listesi ve özet rapor.
- GitHub Actions ve geçici Git depolarıyla kabul testleri.
