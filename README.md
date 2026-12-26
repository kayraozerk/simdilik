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

Python 3.11+ ve Git gerekir. Başka bağımlılığı yok.

```sh
uv tool install git+https://github.com/kayraozerk/simdilik
```

## Kullanım

```sh
simdilik ekle --ne "ödeme testi kapalı" --neden "test sunucusu yanıt vermiyor" --bitis 14g
simdilik denetle --taban main
simdilik uzat k7f3 --bitis 2027-02-01 --neden "sunucu ocakta açılacak"
simdilik kapat k7f3 --sonuc "sunucu açıldı, test çalışıyor"
```

`ekle` sana koda yapıştıracağın satırı verir. Yorum olarak susturmanın yanına koy ya da hemen üstüne ayrı bir yorum satırı ekle. Kayıt `.simdilik/` klasöründe durur ve kodla birlikte commit edilir.

| Komut | Kullanım |
| --- | --- |
| `ekle` | `--ne`, `--neden`, `--bitis`, isteğe bağlı `--sahip` ve `--bedel` |
| `liste [--json]` | Açık kayıtların geçerli bitişi, gecikmesi, uzatma sayısı ve işaretleri |
| `uzat ID` | `--bitis`, `--neden`, isteğe bağlı `--kim`. Üçüncü ve sonraki uzatmalar görünür. |
| `kapat ID` | İşareti kaldırdıktan sonra çalıştır. `--sonuc` ve `--kim` isteğe bağlı. |
| `denetle [--taban REF]` | Taban yoksa kayıt ve işaret bütünlüğü. Taban varsa ortak ataya göre yeni ihlaller. |
| `gunluk [--yaklasan 7]` | Geciken ve yaklaşan kayıtlar. Geciken kayıt varsa çıkış kodu 1. |
| `sahipsiz [--json]` | İşaretsiz susturmalar, son satır değişikliğinden bu yana geçen günle sıralı. Commit edilmemiş satırların yaşı bilinmiyor. |
| `rapor [--json]` | Açık, geciken, kapanan ve uzatılan kayıtlar ile ortanca kapanma süresi |

`denetle` için çıkış kodları 0 temiz, 1 ihlal, 2 kullanım hatasıdır. Bitişi geçen kayıtlar PR kapısında bilgi olarak görünür. `liste`, `sahipsiz` ve `rapor` için JSON çıktı standart çıktıya, tarama uyarıları standart hataya yazılır.

Python’da yorumlar ve dekoratörler sözdizimiyle taranır. Geçersiz Python dosyalarında uyarı verilir ve satır taraması yapılır. JS/TS ve Rust taraması satır tabanlıdır. Çok satırlı ifadeler, dizgiler, iç içe yorumlar ve farklı isimlerle çağrılan araçlar hatalı veya eksik eşleşebilir. Tarama, Git’in izlediği ve yok saymadığı izlenmeyen kaynak dosyalarını kapsar. `.simdilik/` altındaki kaynaklar, ikili dosyalar ve 1 MB üstü kaynaklar kapsam dışıdır.

Python’da `# flake8: noqa`, `pytest.param(marks=...)` ve `pytest.skip()`; JS/TS’de `test.concurrent.skip` ve `xtest`; Rust’ta `#[cfg_attr(..., ignore)]` tarama kapsamında değildir. İşaretsiz eski bir satırı başka bir fonksiyona taşımak yeni susturma sayılabilir. Tarih hesapları UTC’ye göre yapılır. Bozuk kayıt varsa `gunluk` çıkış kodu 1 verir.

## GitHub Actions

Değişiklik denetimi ortak atayı bulmak için tam geçmişe ihtiyaç duyar:

```yaml
on: pull_request
jobs:
  simdilik:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
        with:
          fetch-depth: 0
      - uses: kayraozerk/simdilik@v0.1.0
        with:
          komut: denetle --taban origin/${{ github.base_ref }}
```

Günlük kontrol için `komut: gunluk` kullan. Örnek: [gunluk.yml](.github/workflows/gunluk.yml).

## Ajanlar için not

`AGENTS.md` dosyana ekleyebilirsin:

> Test veya uyarı susturması eklerken `simdilik ekle` ile kayıt aç ve üretilen işareti susturmanın satırına veya hemen üstüne yorum olarak ekle. Kalıcı bir susturma için `kalıcı: gerekçe` yaz. Bitişi değiştirmek için `simdilik uzat ID` kullan. Susturmayı ve işareti kaldırınca `simdilik kapat ID` çalıştır. PR öncesinde `simdilik denetle --taban REF` ile değişiklikleri denetle.

## Geliştirme

```sh
uv sync
uv run ruff check && uv run ruff format --check
uv run pytest
```

Lisans: [MIT](LICENSE)
