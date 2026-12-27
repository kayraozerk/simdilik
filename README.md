# Şimdilik

"Şimdilik böyle kalsın" diye kapatılan testleri ve susturulan uyarıları takip eden küçük bir komut satırı aracı. Her birine kimlik, sahip, gerekçe ve bitiş tarihi verir.

*A small CLI that gives every "temporary" skipped test or silenced warning an owner, a reason and an end date.*

```python
# şimdilik(k7f3): ödeme testi kapalı
@pytest.mark.skip
def test_odeme(): ...
```

İşareti silip `skip` satırını bırakırsan araç bunu fark eder:

```
$ simdilik denetle --taban main
.simdilik/k7f3.toml:1  Açık kaydın kodda işareti yok (k7f3).  İşareti ekle veya `kapat` kullan.
tests/test_odeme.py:3  Susturmanın işareti kaldırılmış (k7f3).  Susturmayı kaldır, şimdilik işareti ekle veya kalıcı gerekçe yaz.
```

## Neden?

Geçici çözümler hata vermez, o yüzden unutulur. Kodu yapay zekâ ajanları yazdıkça sayıları da artıyor: ajan "şimdilik" yazar, oturumu kapanır, geriye sahibi olmayan bir `skip` kalır.

Araç üç ilkeye dayanır:

- **Uzatmak serbest, gerekçesiz uzatmak değil.** İlk tarih değişmez, her uzatma isim ve nedenle kayda eklenir.
- **PR'ı yalnız kendi getirdiği sorun durdurur.** Süresi dolmuş eski kayıtlar ayrı günlük kontrolde görünür; acil bir düzeltmeyi kilitlemez.
- **Kalıcı olana kalıcı denir.** `kalıcı: neden` yazmak, sahte bir tarih uydurmaktan iyidir.

Süresi dolan TODO'ları yakalayan araçlar zaten var, örneğin ESLint için [`expiring-todo-comments`](https://github.com/sindresorhus/eslint-plugin-unicorn/blob/main/docs/rules/expiring-todo-comments.md). Şimdilik'in farkı uzatma geçmişini tutması, işareti silinen susturmayı yakalaması ve eski borcu yeni sorundan ayırmasıdır.

## Kurulum

Python 3.11+ ve Git gerekir. Çalışma zamanı bağımlılığı yoktur.

```sh
uv tool install git+https://github.com/kayraozerk/simdilik@v1.0.0
simdilik --version
```

## İlk kayıt

```sh
simdilik ekle --ne "Bağlantı testi kapalı" --neden "Test sunucusu yanıt vermiyor" --bitis 14g --yer tests/test_baglanti.py:3
simdilik denetle --taban main
```

`--yer` Python ve Rust dosyalarında susturmanın hemen üstüne bir işaret ekler. JS/TS için `--yer` vermeden kayıt açıp ekrana yazılan işareti susturmanın yanına veya hemen üstüne yorum olarak ekle. İşareti ve `.simdilik/` kaydını birlikte commit et.

Örneğin `k7f3` kaydının işareti Python’da `# şimdilik(k7f3): Bağlantı testi kapalı`, JS’de `// şimdilik(k7f3): Bağlantı testi kapalı` olur.

Kayıtları `simdilik liste`, işaretsiz susturmaları `simdilik sahipsiz`, yaklaşan veya geçen bitişleri `simdilik gunluk` ile gör. Süreyi `uzat` ile gerekçeli olarak değiştir. Susturmayı ve işareti kaldırınca `kapat` ile kaydı kapat. Kalıcı bir susturma için yorumda `kalıcı: gerekçe` yaz.

[Ayarlar, tarama sınırları, GitHub Actions ve pre-commit kurulumu](docs/sinirlar.md)

## Uyumluluk sözü

1.x boyunca `.simdilik/*.toml` alanları, işaret biçimleri, komut ve seçenek adları, çıkış kodları ve JSON alanları geriye dönük uyumlu kalır. Yeni alanlar eklenebilir. Küçük sürümler yeni susturma biçimlerini tanıyabilir. Tabanlı denetimde bu biçimlerin tabanda zaten bulunan satırları yeni ihlal sayılmaz. İnsanların okuduğu metin çıktısı değişebilir.

Lisans [MIT](LICENSE).
