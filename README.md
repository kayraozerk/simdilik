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
uv tool install git+https://github.com/kayraozerk/simdilik@v0.3.0
```

## Kullanım

```sh
simdilik ekle --ne "ödeme testi kapalı" --neden "test sunucusu yanıt vermiyor" --bitis 14g --yer tests/test_odeme.py:3
simdilik denetle --taban main
simdilik uzat k7f3 --bitis 2027-02-01 --neden "sunucu ocakta açılacak"
simdilik kapat k7f3 --sonuc "sunucu açıldı, test çalışıyor"
```

`ekle --yer DOSYA:SATIR`, yalnız Python ve Rust dosyalarında işareti tarayıcının gördüğü işaretsiz susturmanın hemen üstüne ekler. JS/TS dosyalarında veya hemen üst satır yalnızca yorum içeriyorsa komut çıkış kodu 2 verir ve elle eklemeyi tarif eder. Rust’ta blok yorumunun kapanış satırı da bu kurala dahildir. `///` ve `//!` belge yorumları istisnadır. Yol, komutu çalıştırdığın dizine göre veya mutlak olabilir. Araç eklemeyi doğrulayamazsa kayıt açmadan hata verir. `--yer` kullanmadan da kayıt açıp ekrana yazılan işareti susturmanın yanına veya hemen üstüne elle ekleyebilirsin. Kayıt `.simdilik/` klasöründe durur ve kodla birlikte commit edilir.

| Komut | Kullanım |
| --- | --- |
| `ekle` | `--ne`, `--neden`, `--bitis`, isteğe bağlı `--sahip`, `--bedel`, `--yer DOSYA:SATIR` |
| `liste [--json]` | Açık kayıtların geçerli bitişi, gecikmesi, uzatma sayısı ve işaretleri |
| `uzat ID` | `--bitis`, `--neden`, isteğe bağlı `--kim`. Üçüncü ve sonraki uzatmalar görünür. |
| `kapat ID` | İşareti kaldırdıktan sonra çalıştır. `--sonuc` ve `--kim` isteğe bağlı. |
| `denetle [--taban REF] [--bicim metin\|github\|json]` | Taban yoksa kayıt ve işaret bütünlüğü. Taban varsa ortak ataya göre yeni ihlaller. |
| `gunluk [--yaklasan 7]` | Geciken ve yaklaşan kayıtlar. Geciken kayıt varsa çıkış kodu 1. |
| `sahipsiz [--tur TÜR] [--json]` | İşaretsiz susturmalar, son satır değişikliğinden bu yana geçen günle sıralı. Commit edilmemiş satırların yaşı bilinmiyor. |
| `rapor [--json]` | Açık, geciken, kapanan ve uzatılan kayıtlar ile ortanca kapanma süresi |

`denetle` için çıkış kodları 0 temiz, 1 ihlal, 2 kullanım hatasıdır. Bitişi geçen kayıtlar PR kapısında bilgi olarak görünür. Varsayılan çıktı `metin`. `--bicim github` satır üstü GitHub bildirimleri üretir. `--bicim json` denetim sonucunu standart çıktıya tek bir nesne olarak yazar. `surum_bicimi` değeri 1, `ihlaller`, `uyarilar` ve `bilgiler` liste, `sahipsiz` ve `suresi_dolan` sayıdır. Tanılarda `dosya`, `satir`, `mesaj` ve `cozum` alanları bulunur. Konum veya çözüm yoksa ilgili alan `null` olur. Kullanım hataları JSON çıktısı üretmez. `liste`, `sahipsiz` ve `rapor` için JSON çıktı standart çıktıya, tarama uyarıları standart hataya yazılır.

## Var olan projeye ekleme

1. Depo kökünde `simdilik sahipsiz` çalıştır. Önce test atlamalarına bakmak için `simdilik sahipsiz --tur test` kullan.
2. Üçüncü taraf ve üretilen kaynakları gerekiyorsa `simdilik.toml` ile hariç tut. Üzerinde çalışacağın geçici susturmalar için `simdilik ekle` ile kayıt aç ve işareti ekle.
3. PR denetimine `simdilik denetle --taban main` ekle. Komut, ana dalla ortak atada bulunan eski sahipsiz susturmaları yeni ihlal olarak saymaz.

### Türler ve filtreleme

| Tür | Örnekler |
| --- | --- |
| `test` | pytest ve unittest dekoratörleri, `pytestmark`, `pytest.param(marks=...)`, JS/TS’de `test.skip.each`, `it.concurrent.skip` ve `xtest`, Rust’ta `ignore` ve `cfg_attr(..., ignore)` |
| `lint` | Python’da `noqa` (Ruff ve Flake8 dosya başı yönergeleri dahil), `eslint-disable`, Rust’ta `allow` |
| `tip` | `type: ignore`, `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck` |
| `kapsam` | `pragma: no cover` |
| `guvenlik` | `nosec` |

`simdilik sahipsiz --tur test --tur tip` bu türlerden en az birini taşıyan satırları listeler. Komut satırındaki türler ayardaki seçimle kesişir. Bir satır listede bir kez görünür ve taşıdığı her türün özetine eklenir. JSON çıktısında tüm türleri `turler` alanında görebilirsin.

### Ayar dosyası

Depo kökünde isteğe bağlı `simdilik.toml`:

```toml
haric = ["vendor/", "src/uretilen/*.py", "ornekler/**/*.ts"]
turler = ["test", "tip"]
```

- `haric` yolları depo köküne göredir. Sondaki `/` bir klasörün tamamını kapsar. Desenlerde `*` eğik çizgiyi geçmez, `**` alt klasörlere de uzanır. Her derinlikteki `node_modules` klasörleri varsayılan olarak kapsam dışıdır.
- `turler` verilmezse tüm türler sayılır. Bir satır, seçili türlerden en az birini taşıyorsa sayılır. Tür seçimi işaret taramasını etkilemez. Hariç dosyaların işaretleri de taranmaz. Açık bir kaydın tek işareti hariç dosyadaysa kayıt işaretsiz görünür.
- Geçersiz ayar çıkış kodu 2 verir. `denetle --taban` iki taramada da güncel ayarı kullanır. Ortak ataya göre eklenen her hariç yol ve seçimden çıkarılan her tür için bilgi verir. Tabandaki geçersiz ayar uyarı verir.

### Tarama sınırları

Tarama, Git’in izlediği ve yok saymadığı izlenmeyen kaynak dosyalarını kapsar. `.simdilik/` altındaki kaynaklar, ikili dosyalar ve 1 MB üstü kaynaklar kapsam dışıdır.

Python’da yorumlar, dekoratörler ve pytest ifadeleri sözdizimiyle taranır. Çok satırlı bir ifadenin içindeki işaret veya kalıcı gerekçe ifadenin ilk satırındaki diğer susturmaları da kapsar. Geçersiz Python dosyalarında uyarı verilir ve satır taraması yapılır. `pytest.skip()` ve `pytest.importorskip()` çağrıları kapsam dışıdır. Bu çağrılar çoğunlukla eksik paket veya dosya gibi ortam koşullarını ifade eder.

Koşullu ifadelerle veya liste birleştirmeyle oluşturulan `marks` değerleri, `xtest.each`, `xit.each`, `test.skip.concurrent` ve iç içe ya da çok satırlı Rust `cfg_attr` ifadeleri tarama kapsamı dışındadır.

JS/TS ve Rust susturmaları satır tabanlı aranır. Çok satırlı ifadeler ve farklı isimlerle çağrılan araçlar eksik eşleşebilir. İşaretsiz eski bir satırı başka bir fonksiyona taşımak yeni susturma sayılabilir. Tarih hesapları UTC’ye göre yapılır. Bozuk kayıt varsa `gunluk` çıkış kodu 1 verir.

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
      - uses: kayraozerk/simdilik@v0.3.0
        with:
          komut: denetle --taban origin/${{ github.base_ref }}
```

Action, `denetle` için varsayılan olarak `--bicim github` kullanır. Başka bir çıktı için `komut` içinde `--bicim` ver. Bildirimlerdeki yollar Git deposunun köküne göredir.

Günlük kontrol için `komut: gunluk` kullan. Örnek: [gunluk.yml](.github/workflows/gunluk.yml).

## pre-commit

`.pre-commit-config.yaml` dosyana ekle:

```yaml
repos:
  - repo: https://github.com/kayraozerk/simdilik
    rev: v0.3.0
    hooks:
      - id: simdilik
```

Hook, `simdilik denetle --taban HEAD` çalıştırır. Komutu elle çalıştırdığında çalışma ağacındaki sahnelenmemiş değişiklikleri de görürsün. Normal `git commit` sırasında pre-commit, izlenen dosyalardaki sahnelenmemiş değişiklikleri geçici olarak gizler. Hook sahnelenen içeriği ve izlenmeyen dosyaları görür. Yeni kaydı işaretle birlikte sahnele, aksi halde hook geçse bile kayıt commit dışında kalabilir.

Henüz `HEAD` yoksa önce ilk commit’i oluşturman gerektiğini bildirir. İlk commit sırasında hook zaten etkinse o commit için `SKIP=simdilik git commit …` kullanabilirsin.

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
