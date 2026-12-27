# Değişiklik günlüğü

## 1.0.0

- 1.x boyunca kayıt, işaret, komut, çıkış kodu ve JSON uyumluluğu. 0.1.0, 0.2.0 ve 0.3.0 ile üretilen kayıtlar için sözleşme testleri ve `simdilik --version`.
- `ekle --yer`, SIGTERM veya SIGHUP ile kesilen yarım yazmayı geri alır. Çok satırlı Python dizgesinin `#` ile başlayan son satırı yorum sanılmaz.
- `uzat` ve `kapat`, kayıttaki ve uzatmalardaki tanınmayan TOML alanlarını korur. Güvenli yazma mümkün değilse dosyayı değiştirmeden çıkış kodu 2 verir.
- `gunluk` kayıt metnini tek satırda gösterir, terminal ve çift yönlü metin denetim karakterlerini ayıklar.
- Ölçüm betiği dışarıdan gelen `GIT_*` değişkenlerini alt süreçlere aktarmaz.
- Sözleşme testleri seçenek adlarını, kayıt yazımını, yok sayılan ve art arda gelen sinyalleri de kapsar.
- Kısa kurulum kılavuzu, [tarama sınırları](docs/sinirlar.md) ve 5.000 dosyalık denetim ölçümü için ayrı betik.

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
