import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from simdilik.cli import main
from simdilik.placement import file_state

SOURCE = Path(__file__).resolve().parents[1] / "src"
SKIP = "@pytest.mark.skip\ndef test_example():\n    pass\n"


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )


def cli(repo, *args, code=0):
    result = subprocess.run(
        [sys.executable, "-m", "simdilik", *args],
        cwd=repo,
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == code, (args, result.stdout, result.stderr)
    return result


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "--allow-empty", "-m", "Test durumu")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2020-01-01T12:00:00+00:00")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T12:00:00+00:00")
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test Kullanıcısı")
    git(tmp_path, "config", "user.email", "simdilik.invalid")
    commit(tmp_path)
    return tmp_path


def add(repo, path="sample.py"):
    marker = cli(
        repo, "ekle", "--ne", "Testi atla", "--neden", "Geçici", "--bitis", "14g"
    ).stdout.strip()
    identifier = re.search(r"\(([^()]+)\)", marker)[1]
    (repo / path).write_text(f"# {marker}\n{SKIP}", encoding="utf-8")
    return identifier, repo / ".simdilik" / f"{identifier}.toml"


def test_add_and_audit_with_turkish_path(repo):
    identifier, record_file = add(repo, "Türkçe boşluk.py")
    record = tomllib.loads(record_file.read_text())
    assert record["id"] == identifier
    assert record["sahip"] == "Test Kullanıcısı"
    assert re.fullmatch(r"[23456789abcdefghjkmnpqrstuvwxyz]{4}", identifier)
    assert record["bitis"] == datetime.now(UTC).date() + timedelta(days=14)
    assert "Sahipsiz susturma: 0" in cli(repo, "denetle").stdout
    cli(repo, "denetle", "--taban", "HEAD")
    rows = json.loads(cli(repo, "liste", "--json").stdout)
    assert rows[0]["yerler"] == [{"dosya": "Türkçe boşluk.py", "satir": 1}]


def test_new_unowned_skip(repo):
    (repo / "new.py").write_text(SKIP)
    assert (
        "new.py:1  Yeni sahipsiz susturma"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    )


def test_existing_skip_and_duplicate(repo):
    path = repo / "old.py"
    path.write_text(SKIP)
    commit(repo)
    cli(repo, "denetle", "--taban", "HEAD")
    path.write_text(SKIP + "\n" + SKIP)
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert output.count("Yeni sahipsiz susturma") == 1
    assert "old.py:5" in output


@pytest.mark.parametrize("rename", ["none", "staged", "unstaged"])
def test_line_shift_and_rename(repo, rename):
    old = repo / "önce eski.py"
    new = repo / "sonra yeni.py"
    contents = SKIP + "\n# Git benzerlik hesabına katılan değişmeyen açıklama.\n" * 10
    old.write_text(contents)
    commit(repo)
    if rename == "staged":
        git(repo, "mv", old.name, new.name)
    elif rename == "unstaged":
        old.rename(new)
    target = old if rename == "none" else new
    target.write_text("\n# Yeni satır\n" + contents)
    status = git(repo, "status", "--porcelain", "-z").stdout
    index = (repo / ".git" / "index").read_bytes()
    cli(repo, "denetle", "--taban", "HEAD")
    assert (repo / ".git" / "index").read_bytes() == index
    assert git(repo, "status", "--porcelain", "-z").stdout == status


def test_manual_date_and_legitimate_extensions(repo):
    identifier, path = add(repo)
    commit(repo)
    original = path.read_text()
    old_end = datetime.now(UTC).date() + timedelta(days=14)
    path.write_text(
        original.replace(f"bitis = {old_end}", f"bitis = {old_end + timedelta(days=1)}")
    )
    assert (
        "tarihi elle değiştirme"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout.lower()
    )
    path.write_text(original)
    for days in (15, 16, 17):
        result = cli(
            repo, "uzat", identifier, "--bitis", f"{days}g", "--neden", "Bir gün daha"
        )
        cli(repo, "denetle", "--taban", "HEAD")
    assert "3 uzatma" in result.stdout
    assert tomllib.loads(path.read_text())["bitis"] == old_end
    commit(repo)
    path.write_text(
        path.read_text().replace('neden = "Bir gün daha"', 'neden = "Değişti"', 1)
    )
    assert "uzatma geçmişi" in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout


@pytest.mark.parametrize("same_line", [False, True])
def test_removed_marker_then_close(repo, same_line):
    identifier, _ = add(repo)
    code = repo / "sample.py"
    if same_line:
        marker, _, body = code.read_text().partition("\n")
        code.write_text(SKIP.replace("mark.skip\n", f"mark.skip  {marker}\n"))
    commit(repo)
    assert "sample.py:" in cli(repo, "kapat", identifier, code=2).stderr
    code.write_text(SKIP)
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert f"sample.py:1  Susturmanın işareti kaldırılmış ({identifier})" in output
    code.write_text("def test_example():\n    pass\n")
    cli(repo, "kapat", identifier, "--sonuc", "Test çalışıyor")
    cli(repo, "denetle", "--taban", "HEAD")
    summary = json.loads(cli(repo, "rapor", "--json").stdout)
    assert summary["kapanan"] == 1
    assert summary["kapanma_suresi_ortanca_gun"] == 0


def test_expired_only_fails_daily(repo):
    identifier, path = add(repo)
    content = path.read_text()
    today = datetime.now(UTC).date()
    path.write_text(
        content.replace(f"acildi = {today}", "acildi = 2020-01-01").replace(
            f"bitis = {today + timedelta(days=14)}", "bitis = 2020-01-02"
        )
    )
    commit(repo)
    assert (
        "Süresi dolmuş açık kayıt: 1" in cli(repo, "denetle", "--taban", "HEAD").stdout
    )
    assert identifier in cli(repo, "gunluk", code=1).stdout


@pytest.mark.parametrize("reason,expected", [("dış sistem", 0), ("   ", 1)])
def test_permanent_requires_reason(repo, reason, expected):
    (repo / "new.py").write_text(f"# kalıcı: {reason}\n{SKIP}")
    cli(repo, "denetle", "--taban", "HEAD", code=expected)


def test_python_string_examples_are_ignored(repo):
    (repo / "examples.py").write_text(
        'example = """\n' + SKIP + "# noqa\n# şimdilik(k7f3): örnek\n" + '"""\n'
        'more = "# type: ignore # nosec"\n'
    )
    assert "Sahipsiz susturma: 0" in cli(repo, "denetle", "--taban", "HEAD").stdout


def test_first_commit_and_non_git_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert "Git deposu" in cli(tmp_path, "denetle", code=2).stderr
    git(tmp_path, "init", "-q")
    assert "ilk commit" in cli(tmp_path, "denetle", code=2).stderr


def test_old_integrity_issues_are_warnings(repo):
    (repo / "old.py").write_text("# simdilik(k7f3): önceki işaret\n" + SKIP)
    commit(repo)
    result = cli(repo, "denetle", "--taban", "HEAD")
    assert "Uyarı: old.py:1  Kayıtsız işaret" in result.stdout
    cli(repo, "denetle", code=1)
    (repo / "old.py").write_text("# simdilik(k7f3): önceki işaret\n" * 2 + SKIP)
    cli(repo, "denetle", "--taban", "HEAD", code=1)


def test_deleted_record_and_reopened_record(repo):
    identifier, path = add(repo)
    opened = path.read_text()
    (repo / "sample.py").unlink()
    cli(repo, "kapat", identifier)
    commit(repo)
    path.write_text(opened)
    assert "yeniden açılmış" in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    path.unlink()
    assert (
        "Kayıt dosyası silinmiş"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    )


def test_languages_fallback_ignored_and_large_files(repo):
    (repo / "broken.py").write_text("x = (  # noqa\n")
    (repo / "script.ts").write_text(
        "// @ts-ignore\nconst a = b;\ndescribe.skip('x', f);\n"
    )
    (repo / "library.rs").write_text("#[ignore]\n#[allow(unused)]\n")
    (repo / ".gitignore").write_text("ignored.py\n")
    (repo / "ignored.py").write_text(SKIP)
    (repo / "large.py").write_text(SKIP + "#" * 1_000_000)
    (repo / "binary.py").write_bytes(SKIP.encode() + b"\0")
    result = cli(repo, "denetle", "--taban", "HEAD", code=1)
    assert "satır taraması" in result.stderr
    assert "Sahipsiz susturma: 5" in result.stdout


def test_blame_age_and_unknown_age(repo):
    (repo / "old.py").write_text(SKIP)
    commit(repo)
    (repo / "new.py").write_text(SKIP)
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert [row["dosya"] for row in rows] == ["old.py", "new.py"]
    assert rows[0]["yas_gun"] > 0
    assert rows[1]["yas_gun"] is None
    assert "satır en son" in cli(repo, "sahipsiz").stdout


def test_merge_base_for_diverged_ref(repo):
    original = git(repo, "rev-parse", "HEAD").stdout.strip()
    git(repo, "checkout", "-b", "taban")
    (repo / "skip.py").write_text(SKIP)
    commit(repo)
    git(repo, "checkout", "--detach", original)
    (repo / "skip.py").write_text(SKIP)
    assert (
        "Yeni sahipsiz susturma"
        in cli(repo, "denetle", "--taban", "taban", code=1).stdout
    )
    assert (
        "Taban bulunamadı"
        in cli(repo, "denetle", "--taban", "eksik-ref", code=2).stderr
    )


@pytest.mark.parametrize(
    "source",
    [
        "x = 1  # kalıcı: # noqa\n",
        "x = 1; /* kalici: eslint-disable-line */\n",
        "x = 1; /* kalici: */ // @ts-ignore\n",
        "x = 1  # kalıcı: # nosec B101\n",
        "x = 1; /* kalici: eslint-disable-line no-alert */\n",
    ],
)
def test_permanent_requires_text_beyond_directives(repo, source):
    suffix = "js" if ";" in source else "py"
    (repo / f"new.{suffix}").write_text(source)
    cli(repo, "denetle", "--taban", "HEAD", code=1)


@pytest.mark.parametrize("using_record", [False, True])
def test_inline_marker_cannot_cover_following_line(repo, using_record):
    source = "a = 1  # noqa  # kalıcı: gerekli\nb = 2  # noqa\n"
    if using_record:
        add(repo)
        marker = (repo / "sample.py").read_text().split("\n")[0]
        source = source.replace("# kalıcı: gerekli", marker)
    (repo / "sample.py").write_text(source)
    assert (
        "sample.py:2  Yeni sahipsiz"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    )


def test_action_uses_safe_python_path(repo):
    import shlex

    action = (SOURCE.parent / "action.yml").read_text()
    command = action.split("run: |\n", 1)[1].strip()
    args = shlex.split(command)
    assert "-P" in args
    result = subprocess.run(
        [sys.executable, *args[1:-1], "denetle"],
        cwd=repo,
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_commands_share_utc_date(repo, monkeypatch):
    monkeypatch.setenv("TZ", "Pacific/Kiritimati")
    identifier, path = add(repo)
    (repo / "sample.py").unlink()
    monkeypatch.setenv("TZ", "Pacific/Pago_Pago")
    cli(repo, "kapat", identifier)
    record = tomllib.loads(path.read_text())
    assert record["acildi"] == record["kapandi"]


@pytest.mark.parametrize("command", ["uzat", "kapat"])
def test_invalid_change_does_not_write_record(repo, command):
    identifier, path = add(repo)
    (repo / "sample.py").unlink()
    today = datetime.now(UTC).date()
    original = path.read_text() + (
        f"\n[[uzatma]]\ntarih = {today + timedelta(days=20)}\n"
        f'yeni_bitis = {today + timedelta(days=25)}\nkim = "Test"\nneden = "Test"\n'
    )
    path.write_text(original)
    args = ["--bitis", "30g", "--neden", "Test"] if command == "uzat" else []
    cli(repo, command, identifier, *args, code=2)
    assert path.read_text() == original


@pytest.mark.parametrize(
    ("suffix", "source"),
    [
        ("py", "x = 1  # NOQA\n"),
        ("py", "# ruff: noqa: F401\n"),
        ("py", "pytestmark = [pytest.mark.skip, pytest.mark.xfail()]\n"),
        ("py", "from pytest import mark as m\n@m.skip\ndef test_a(): pass\n"),
        (
            "py",
            "from unittest import skip as omit\n@omit('test')\ndef test_a(): pass\n",
        ),
        ("js", "/* a */ it.skip('a', f);\n"),
        ("js", "/* a */ // eslint-disable-line\n"),
        ("js", "it.skip.each([1])('a', f);\n"),
        ("rs", "#![allow(unused)]\n"),
    ],
)
def test_additional_suppression_syntax(repo, suffix, source):
    (repo / f"new.{suffix}").write_text(source)
    cli(repo, "denetle", "--taban", "HEAD", code=1)


def test_daily_fails_on_invalid_record(repo):
    _, record = add(repo)
    record.write_text(
        record.read_text().replace('sahip = "Test Kullanıcısı"', 'sahip = ""')
    )
    assert "Geçersiz kayıt" in cli(repo, "gunluk", code=1).stderr


def test_removed_marker_cannot_trade_with_old_unowned_skip(repo):
    identifier, _ = add(repo)
    path = repo / "sample.py"
    path.write_text(
        path.read_text() + "\n" + SKIP.replace("test_example", "test_other")
    )
    commit(repo)
    path.write_text(SKIP)
    cli(repo, "kapat", identifier)
    assert (
        f"işareti kaldırılmış ({identifier})"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    )


def test_multiline_decorator_accepts_marker_on_last_line(repo):
    add(repo)
    path = repo / "sample.py"
    marker = path.read_text().split("\n")[0]
    path.write_text(
        f"@pytest.mark.skip(\n    reason='test'\n)  {marker}\ndef test_a(): pass\n"
    )
    cli(repo, "denetle", "--taban", "HEAD")


def test_action_uses_python_314():
    assert "python-version: '3.14'" in (SOURCE.parent / "action.yml").read_text()


def test_form_feed_preserves_python_line_numbers(repo):
    (repo / "sample.py").write_text("\fvalue = 1\nother = 2  # noqa\n")
    assert (
        "sample.py:2  Yeni sahipsiz"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    )
    output = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert output[0]["metin"] == "other = 2 # noqa"


def test_permanent_label_is_case_insensitive(repo):
    (repo / "sample.py").write_text("a = 1  # noqa  # Kalıcı: gerekli\n")
    cli(repo, "denetle", "--taban", "HEAD")


def test_deep_toml_is_format_error(repo):
    _, record = add(repo)
    record.write_text("id = " + "[" * 20_000)
    result = cli(repo, "denetle", code=1)
    assert "Geçersiz kayıt" in result.stdout
    assert "Traceback" not in result.stderr


def test_unborn_nested_git_does_not_break_renames(repo):
    nested = repo / "ic"
    nested.mkdir()
    git(nested, "init", "-q")
    (nested / "sample.py").write_text(SKIP)
    cli(repo, "denetle", "--taban", "HEAD")


def test_baseline_reads_blobs_in_one_git_batch(repo, monkeypatch):
    from simdilik.audit import base_snapshot
    from simdilik.repository import Repository

    for path in ("a.py", "b.py", "c.py"):
        (repo / path).write_text(SKIP)
    commit(repo)
    repository = Repository(repo)
    original_git = repository.git
    cat_file_calls = []

    def capture(*args, **kwargs):
        if args[0] == "cat-file":
            cat_file_calls.append(args)
        return original_git(*args, **kwargs)

    monkeypatch.setattr(repository, "git", capture)
    snapshot = base_snapshot(repository, "HEAD")
    assert len(snapshot.suppressions) == 3
    assert cat_file_calls == [("cat-file", "--batch")]


def test_shallow_clone_error_suggests_fetch_depth(repo, tmp_path):
    commit(repo)
    clone = tmp_path / "sig"
    git(repo, "clone", "--depth", "1", repo.as_uri(), str(clone))
    assert "fetch-depth: 0" in cli(clone, "denetle", "--taban", "HEAD^", code=2).stderr


def test_missing_git_error_is_turkish(repo, monkeypatch):
    monkeypatch.setenv("PATH", str(repo / "no-bin"))
    assert "Git bulunamadı" in cli(repo, "denetle", code=2).stderr


@pytest.mark.parametrize("suffix", ["js", "rs"])
def test_non_utf8_source_reports_warning(repo, suffix):
    (repo / f"sample.{suffix}").write_bytes(b"// \xff")
    assert f"sample.{suffix}:1" in cli(repo, "denetle").stderr


@pytest.mark.parametrize(
    ("suffix", "source", "suppression_line"),
    [
        ("ts", 'const glob = "src/*.ts";\nit.skip("real", f);\n', 2),
        ("js", "const glob = 'src/*';\nit.skip('real', f);\n", 2),
        ("js", 'const url = "https://example.invalid"; it.skip("real", f);\n', 1),
        (
            "ts",
            'const example = `src/*\nit.skip("fake", f);\n`; it.skip("real", f);\n',
            3,
        ),
        (
            "js",
            '// unused ` "\nconst glob = "src/*";\nit.skip("real", f);\n',
            3,
        ),
        ("js", 'const quotes = /["\'`/*]/;\nit.skip("real", f);\n', 2),
        (
            "js",
            'if (ready) /["\'`/*]/.test(input);\nit.skip("real", f);\n',
            2,
        ),
        (
            "js",
            'const quotes = /* note */ /[`/*]/;\nit.skip("real", f);\nconst later = `end`;\n',
            2,
        ),
        ("ts", 'const broken = "src/*\nit.skip("real", f);\n', 2),
        ("js", "const broken = 'src/*\nit.skip('real', f);\n", 2),
        ("rs", 'let pattern = "src/*";\n#[allow(unused)]\n', 2),
        ("rs", "fn pattern<'a>() -> &'a str { \"src/*\" }\n#[allow(unused)]\n", 2),
        ("rs", 'let quote = \'"\'; let pattern = "src/*";\n#[allow(unused)]\n', 2),
        (
            "rs",
            'let pattern = r##"src/* "quoted" "#\n#[ignore]\n"##;\n#[allow(unused)]\n',
            4,
        ),
    ],
)
def test_c_literals_do_not_hide_suppressions(repo, suffix, source, suppression_line):
    filename = f"sample.{suffix}"
    (repo / filename).write_text(source)
    result = cli(repo, "denetle", "--taban", "HEAD", code=1)
    assert f"{filename}:{suppression_line}  Yeni sahipsiz susturma." in result.stdout
    assert "Sahipsiz susturma: 1" in result.stdout


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("class A:\n    x = 1  # noqa\n", "class B:\n    x = 1  # noqa\n"),
        ("def old():\n    x = 1  # noqa\n", "def new():\n    x = 1  # noqa\n"),
        (
            "def test_example():\n    x = 1  # noqa\n",
            "class TestExample:\n    def test_example(self):\n        x = 1  # noqa\n",
        ),
    ],
)
def test_existing_suppression_follows_removed_scope(repo, old, new):
    path = repo / "sample.py"
    path.write_text(old)
    commit(repo)
    path.write_text(new)
    cli(repo, "denetle", "--taban", "HEAD")


@pytest.mark.parametrize("broken_baseline", [True, False])
def test_existing_suppression_matches_across_python_fallback(repo, broken_baseline):
    path = repo / "sample.py"
    valid = "def test_example():\n    x = 1  # noqa\n"
    broken = valid + "x = (\n"
    path.write_text(broken if broken_baseline else valid)
    commit(repo)
    path.write_text(valid if broken_baseline else broken)
    cli(repo, "denetle", "--taban", "HEAD")


def test_retained_scope_cannot_transfer_suppression(repo):
    path = repo / "sample.py"
    path.write_text("def a():\n    x = 1  # noqa\n\ndef b():\n    x = 1\n")
    commit(repo)
    path.write_text("def a():\n    x = 1\n\ndef b():\n    x = 1  # noqa\n")
    result = cli(repo, "denetle", "--taban", "HEAD", code=1)
    assert "sample.py:5  Yeni sahipsiz susturma." in result.stdout


def test_removed_marker_reports_id_after_scope_rename(repo):
    identifier, _ = add(repo)
    path = repo / "sample.py"
    commit(repo)
    path.write_text(SKIP.replace("test_example", "test_renamed"))
    cli(repo, "kapat", identifier)
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert f"sample.py:1  Susturmanın işareti kaldırılmış ({identifier})." in output


@pytest.mark.parametrize(
    ("directive", "separator", "closing"),
    [
        ("// eslint-disable-line no-x", " -- ", ""),
        ("// eslint-disable-line no-x", "\t-- ", ""),
        ("/* eslint-disable-line no-x", " -- ", " */"),
    ],
)
def test_removed_eslint_description_reports_id(repo, directive, separator, closing):
    identifier, _ = add(repo, "sample.js")
    path = repo / "sample.js"
    marker = path.read_text().removeprefix("# ").split("\n", 1)[0]
    source = f"f(); {directive}"
    path.write_text(f"{source}{separator}{marker}{closing}\n")
    commit(repo)
    path.write_text(f"{source}{closing}\n")
    cli(repo, "kapat", identifier)
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert f"sample.js:1  Susturmanın işareti kaldırılmış ({identifier})." in output


def test_jsx_closing_tag_does_not_hide_comment(repo):
    (repo / "a.jsx").write_text("const a = <div>a</div> /* eslint-disable-line */\n")
    assert "a.jsx:1" in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout


def test_suppression_types_and_repeatable_filter(repo):
    (repo / "sample.py").write_text(
        "value = 1  # noqa  # type: ignore  # nosec B101  # pragma: no cover\n" + SKIP
    )
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert set(rows[0]) == {"dosya", "satir", "metin", "yas_gun", "turler"}
    assert rows[0]["turler"] == ["lint", "tip", "kapsam", "guvenlik"]
    assert rows[1]["turler"] == ["test"]
    assert json.loads(cli(repo, "sahipsiz", "--json", "--tur", "test").stdout) == [
        rows[1]
    ]
    result = cli(repo, "sahipsiz", "--tur", "tip", "--tur", "test", "--tur", "tip")
    assert result.stdout.count("sample.py:1") == 1
    assert "[lint, tip, kapsam, guvenlik]" in result.stdout
    assert (
        "Türlere göre: test: 1, lint: 1, tip: 1, kapsam: 1, guvenlik: 1"
        in result.stdout
    )
    assert "geçersiz seçim" in cli(repo, "sahipsiz", "--tur", "başka", code=2).stderr


def test_excluded_paths_and_default_node_modules(repo):
    (repo / "simdilik.toml").write_text(
        'haric = ["vendor/", "src/uretilen/*.py", "build/**/*.py"]'
    )
    excluded = [
        "node_modules/outer.py",
        "src/node_modules/inner.py",
        "vendor/pkg/inner.py",
        "src/uretilen/file.py",
        "build/direct.py",
        "build/dist/nested.py",
    ]
    included = [
        "vendor_extra/file.py",
        "src/uretilen/nested/file.py",
        "src/node_modules.py",
    ]
    for name in excluded + included:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SKIP)
    (repo / excluded[0]).write_text("# simdilik(k7f3): örnek\n" + SKIP)
    commit(repo)
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert {row["dosya"] for row in rows} == set(included)
    result = cli(repo, "denetle")
    assert "Kayıtsız işaret" not in result.stdout
    assert "Sahipsiz susturma: 3" in result.stdout


def test_type_choices_do_not_hide_markers(repo):
    identifier, _ = add(repo)
    (repo / "plain.py").write_text("a = 1  # noqa  # type: ignore\nb = 2  # noqa\n")
    (repo / "simdilik.toml").write_text('turler = ["tip"]')
    result = cli(repo, "denetle", "--taban", "HEAD", code=1)
    assert "işareti yok" not in result.stdout
    assert "Sahipsiz susturma: 1" in result.stdout
    assert "plain.py:1  Yeni sahipsiz susturma" in result.stdout
    assert json.loads(cli(repo, "sahipsiz", "--tur", "lint", "--json").stdout) == []
    rows = json.loads(cli(repo, "liste", "--json").stdout)
    assert rows[0]["id"] == identifier
    assert rows[0]["yerler"] == [{"dosya": "sample.py", "satir": 1}]


def test_excluding_open_record_marker_reports_missing(repo):
    identifier, _ = add(repo)
    (repo / "simdilik.toml").write_text('haric = ["sample.py"]\nturler = []')
    assert f"işareti yok ({identifier})" in cli(repo, "denetle", code=1).stdout
    assert (
        f"işareti yok ({identifier})"
        in cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('haric = [""]', "haric"),
        ('haric = ["/tmp/a"]', "depo köküne"),
        ('haric = ["C:/vendor"]', "depo köküne"),
        ('haric = ["src/../vendor/"]', "depo köküne"),
        ("haric = [1]", "haric"),
        ('haric = "vendor/"', "haric"),
        ('turler = "test"', "turler"),
        ("turler = [1]", "turler"),
        ('turler = ["başka"]', "Bilinmeyen tür"),
        ("diger = []", "Bilinmeyen ayar"),
        ("haric = [", "TOML sözdizimi"),
    ],
)
def test_invalid_working_settings(repo, content, message):
    (repo / "simdilik.toml").write_text(content)
    result = cli(repo, "sahipsiz", "--json", code=2)
    assert "simdilik.toml" in result.stderr
    assert message in result.stderr
    assert result.stdout == ""


def test_narrowing_first_config_prints_each_change_without_failing(repo):
    (repo / "sample.py").write_text(SKIP)
    commit(repo)
    (repo / "simdilik.toml").write_text(
        'haric = ["sample.py", "vendor/"]\nturler = ["test"]'
    )
    output = cli(repo, "denetle", "--taban", "HEAD").stdout
    assert "Sahipsiz susturma: 0" in output
    assert output.count("Bilgi: ") == 6
    for entry in ("sample.py", "vendor/", "lint", "tip", "kapsam", "guvenlik"):
        assert f": {entry}\n" in output


def test_expansion_uses_working_settings_for_baseline(repo):
    settings = repo / "simdilik.toml"
    settings.write_text('haric = ["sample.py"]\nturler = ["tip"]')
    (repo / "sample.py").write_text(SKIP)
    (repo / "other.py").write_text(SKIP)
    commit(repo)
    settings.unlink()
    output = cli(repo, "denetle", "--taban", "HEAD").stdout
    assert "Sahipsiz susturma: 2" in output
    assert "Bilgi: " not in output


def test_existing_settings_only_report_new_narrowing(repo):
    settings = repo / "simdilik.toml"
    settings.write_text('haric = ["vendor/"]\nturler = ["test", "tip"]')
    commit(repo)
    settings.write_text('haric = ["vendor/", "examples/"]\nturler = ["test", "lint"]')
    output = cli(repo, "denetle", "--taban", "HEAD").stdout
    assert output.count("Bilgi: ") == 2
    assert "yeni haric değeri: examples/" in output
    assert "çıkarılan tür: tip" in output


def test_invalid_baseline_settings_warn(repo):
    settings = repo / "simdilik.toml"
    settings.write_text('haric = "vendor/"')
    (repo / "sample.py").write_text(SKIP)
    commit(repo)
    settings.write_text('turler = ["test"]')
    result = cli(repo, "denetle", "--taban", "HEAD")
    assert "Uyarı: Tabandaki simdilik.toml" in result.stderr
    assert "Sahipsiz susturma: 1" in result.stdout


@pytest.mark.parametrize("excluded", ["vendor", "nested/node_modules"])
def test_moving_from_excluded_directory_is_new(repo, excluded):
    path = repo / excluded / "sample.py"
    path.parent.mkdir(parents=True)
    path.write_text(SKIP)
    (repo / "simdilik.toml").write_text('haric = ["vendor/"]')
    commit(repo)
    git(repo, "mv", str(path), "sample.py")
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert "sample.py:1  Yeni sahipsiz susturma" in output


@pytest.mark.parametrize(
    ("extension", "source", "kind"),
    [
        ("py", "# flake8: noqa\n", "lint"),
        ("py", "case = pytest.param(1, marks=pytest.mark.skip)\n", "test"),
        ("py", "case = pytest.param(1, marks=[pytest.mark.xfail])\n", "test"),
        (
            "py",
            "from pytest import param as p\ncase = p(1, marks=(pytest.mark.skipif(True),))\n",
            "test",
        ),
        ("js", "it.concurrent.skip('a', f);\n", "test"),
        ("js", "test.concurrent.skip('a', f);\n", "test"),
        ("js", "describe.concurrent.skip('a', f);\n", "test"),
        ("js", "test.skip.each([1])('a', f);\n", "test"),
        ("js", "xtest('a', f);\n", "test"),
        ("ts", "// @ts-nocheck\n", "tip"),
        ("rs", "#[cfg_attr(any(unix, windows), ignore)]\n", "test"),
        ("rs", '#[cfg_attr(feature = "a,b)", ignore = "reason")]\n', "test"),
        ("rs", '#[ignore = "reason"]\n', "test"),
    ],
)
def test_new_forms_and_baseline_compatibility(repo, extension, source, kind):
    path = repo / f"sample.{extension}"
    path.write_text(source)
    cli(repo, "denetle", "--taban", "HEAD", code=1)
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert len(rows) == 1
    assert rows[0]["turler"] == [kind]
    commit(repo)
    result = cli(repo, "denetle", "--taban", "HEAD")
    assert "Sahipsiz susturma: 1" in result.stdout


@pytest.mark.parametrize(
    ("extension", "source"),
    [
        (
            "py",
            'text = """\n# flake8: noqa\npytest.param(1, marks=pytest.mark.skip)\n"""\n'
            "# pytest.param(1, marks=pytest.mark.skip)\n"
            "pytest.param(1, marks=[pytest.mark.other])\n"
            'pytest.skip("eksik dosya")\npytest.importorskip("paket")\n',
        ),
        (
            "ts",
            'const text = `// @ts-nocheck\nxtest("x", f);\n`;\n'
            '// test.concurrent.skip("x", f);\n// xtest("x", f);\n',
        ),
        (
            "rs",
            'const TEXT: &str = "\n#[cfg_attr(unix, ignore)]\n";\n'
            "/* /* nested */ #[cfg_attr(unix, ignore)] */\n"
            '#[cfg_attr(ignore, doc = "ignore")]\n',
        ),
    ],
)
def test_examples_and_unrelated_constructs_are_ignored(repo, extension, source):
    (repo / f"sample.{extension}").write_text(source)
    assert json.loads(cli(repo, "sahipsiz", "--json").stdout) == []


def test_multiline_python_display_and_marker_comparison(repo):
    path = repo / "sample.py"
    source = (
        "pytestmark = [\n    pytest.mark.other,\n    pytest.mark.skipif(True),\n]\n"
        "case = pytest.param(\n    1,\n    marks=[pytest.mark.xfail],\n)\n"
        "@pytest.mark.skip(\n    reason='example',\n)\ndef test_a(): pass\n"
    )
    path.write_text(source)
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert [row["satir"] for row in rows] == [1, 5, 9]
    assert "pytestmark = [ … pytest.mark.skipif(True)" in rows[0]["metin"]
    assert "pytest.param( … marks=[pytest.mark.xfail]" in rows[1]["metin"]
    assert "@pytest.mark.skip(" in rows[2]["metin"]
    assert rows[0]["metin"] in cli(repo, "sahipsiz").stdout

    identifier, _ = add(repo)
    marker = path.read_text().splitlines()[0]
    path.write_text(
        source.replace(
            "marks=[pytest.mark.xfail],", f"marks=[pytest.mark.xfail], {marker}"
        )
    )
    commit(repo)
    path.write_text(source)
    cli(repo, "kapat", identifier)
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert f"sample.py:5  Susturmanın işareti kaldırılmış ({identifier})" in output
    assert "Yeni sahipsiz susturma" not in output


def test_moving_open_record_marker_into_excluded_directory_is_missing(repo):
    identifier, _ = add(repo)
    (repo / "simdilik.toml").write_text('haric = ["vendor/"]')
    commit(repo)
    (repo / "vendor").mkdir()
    git(repo, "mv", "sample.py", "vendor/sample.py")
    result = cli(repo, "denetle", "--taban", "HEAD", code=1)
    assert f"işareti yok ({identifier})" in result.stdout


def test_combined_types_on_javascript_and_rust_lines(repo):
    (repo / "sample.ts").write_text("test.concurrent.skip('a', f); // @ts-ignore\n")
    (repo / "sample.rs").write_text("#[cfg_attr(unix, ignore, allow(unused))]\n")
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert [(row["dosya"], row["turler"]) for row in rows] == [
        ("sample.rs", ["test", "lint"]),
        ("sample.ts", ["test", "tip"]),
    ]


def test_root_relative_exclusion_keeps_record_files(repo):
    identifier, _ = add(repo)
    (repo / "simdilik.toml").write_text('haric = ["./"]')
    rows = json.loads(cli(repo, "liste", "--json").stdout)
    assert rows[0]["id"] == identifier
    assert rows[0]["yerler"] == []


@pytest.mark.parametrize(
    ("pattern", "excluded", "included"),
    [
        (
            "paketler/*/uretilen/",
            "paketler/a/uretilen/sub/x.py",
            "paketler/a/b/uretilen/x.py",
        ),
        ("src/*/", "src/a/sub/x.py", "src/x.py"),
        ("src/**/", "src/a/sub/x.py", "src/x.py"),
        ("vendor**/", "vendor_x/sub/x.py", "vendor_x.py"),
        ("**/vendor/", "vendor/x.py", "vendor_extra/x.py"),
        ("**/vendor/", "a/b/vendor/sub/x.py", "a/b/vendor.py"),
    ],
)
def test_wildcard_directory_exclusions(repo, pattern, excluded, included):
    for name in (excluded, included):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SKIP)
    commit(repo)
    (repo / "simdilik.toml").write_text(f'haric = ["{pattern}"]')
    rows = json.loads(cli(repo, "sahipsiz", "--json").stdout)
    assert [row["dosya"] for row in rows] == [included]
    assert "Sahipsiz susturma: 1" in cli(repo, "denetle", "--taban", "HEAD").stdout


@pytest.mark.parametrize("character", ["\n", "\x1b", "\x7f", "\x85", "\t", "\0"])
def test_control_characters_in_working_and_base_exclusions(repo, character):
    settings = repo / "simdilik.toml"
    settings.write_text("haric = " + json.dumps([f"x{character}fake"]))
    result = cli(repo, "denetle", "--taban", "HEAD", code=2)
    assert "haric" in result.stderr and "denetim karakteri" in result.stderr
    assert character not in result.stderr.removesuffix("\n")
    assert result.stdout == ""
    commit(repo)
    settings.unlink()
    result = cli(repo, "denetle", "--taban", "HEAD")
    assert "Uyarı: Tabandaki" in result.stderr
    assert "denetim karakteri" in result.stderr
    assert character not in result.stderr.removesuffix("\n")
    assert result.stdout == "Sahipsiz susturma: 0\n"


@pytest.mark.parametrize("case", ["marker", "permanent", "second_param"])
def test_removed_parameter_owner_with_shared_opening_line(repo, case):
    path = repo / "sample.py"
    opening = "x = pytest.param(  # noqa"
    closing = ")"
    if case == "second_param":
        opening = "x = [pytest.param(0, marks=pytest.mark.skip), pytest.param("
        closing = ")]"
    if case == "permanent":
        owner = "# kalıcı: donanım yok"
        expected = "Yeni sahipsiz susturma."
    else:
        identifier, _ = add(repo)
        owner = path.read_text().splitlines()[0]
        expected = f"Susturmanın işareti kaldırılmış ({identifier})."

    start = f"import pytest\n{opening}\n    1,\n"
    end = f"    marks=pytest.mark.skip{closing}\n"
    path.write_text(start + f"    {owner}\n" + end)
    commit(repo)
    assert json.loads(cli(repo, "sahipsiz", "--json").stdout) == []

    path.write_text(start + end)
    if case != "permanent":
        cli(repo, "kapat", identifier)
    output = cli(repo, "denetle", "--taban", "HEAD", code=1).stdout
    assert f"sample.py:2  {expected}" in output


def test_multiline_decorator_owner_still_covers_opening_line(repo):
    (repo / "sample.py").write_text(
        "@pytest.mark.skip(  # noqa\n    reason='x'  # kalıcı: donanım yok\n)\ndef test_a(): pass\n"
    )
    assert json.loads(cli(repo, "sahipsiz", "--json").stdout) == []


def test_many_recursive_wildcards_finish_on_near_miss(repo):
    pattern = "**a" * 30 + "b.py"
    (repo / "simdilik.toml").write_text(f'haric = ["{pattern}"]')
    prefix = "a" * 200
    for ending in ("b.py", "c.py"):
        (repo / (prefix + ending)).write_text(SKIP)
    result = subprocess.run(
        [sys.executable, "-m", "simdilik", "sahipsiz", "--json"],
        cwd=repo,
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    assert [row["dosya"] for row in json.loads(result.stdout)] == [prefix + "c.py"]


def test_type_filter_warns_only_for_types_outside_config(repo):
    (repo / "simdilik.toml").write_text('turler = ["test"]')
    (repo / "sample.py").write_text(SKIP)
    result = cli(repo, "sahipsiz", "--tur", "lint", "--json")
    assert json.loads(result.stdout) == []
    assert "--tur lint" in result.stderr and "simdilik.toml" in result.stderr
    assert "turler" in result.stderr
    mixed = cli(repo, "sahipsiz", "--tur", "lint", "--tur", "test", "--json")
    assert "--tur lint" in mixed.stderr
    assert json.loads(mixed.stdout)[0]["turler"] == ["test"]
    assert cli(repo, "sahipsiz", "--tur", "test").stderr == ""


def test_package_a_audit_formats(repo):
    (repo / "old.py").write_text("# simdilik(k7f3): eski işaret\n" + SKIP)
    commit(repo)
    (repo / "new.py").write_text(SKIP)
    (repo / "broken.py").write_text("x = (\n")
    (repo / "simdilik.toml").write_text('haric = ["vendor/"]')

    result = cli(repo, "denetle", "--taban", "HEAD", "--bicim", "json", code=1)
    report = json.loads(result.stdout)
    assert result.stderr == ""
    assert report["surum_bicimi"] == 1
    assert report["sahipsiz"] == 1
    assert [(row["dosya"], row["satir"]) for row in report["ihlaller"]] == [
        ("new.py", 1)
    ]
    assert {row["dosya"] for row in report["uyarilar"]} == {"broken.py", "old.py"}
    assert "vendor/" in report["bilgiler"][0]["mesaj"]

    result = cli(repo, "denetle", "--taban", "HEAD", "--bicim", "github", code=1)
    assert "::error file=new.py,line=1,title=İhlal::Yeni sahipsiz" in result.stdout
    assert "::warning file=broken.py,line=1,title=Uyarı::Python" in result.stdout
    assert "::warning file=old.py,line=1,title=Uyarı::Kayıtsız" in result.stdout
    assert "::notice title=Bilgi::simdilik.toml" in result.stdout
    assert result.stderr == ""


def test_package_a_github_escapes_path_and_message(repo):
    path = repo / "a%0A:,\r\n::warning title=ek.py"
    path.write_text("# simdilik(%0A::warning,deneme): örnek\n" + SKIP)
    lines = cli(repo, "denetle", "--bicim", "github", code=1).stdout.splitlines()
    assert len(lines) == 2
    assert "file=a%250A%3A%2C%0D%0A%3A%3Awarning title=ek.py,line=1" in lines[0]
    assert "(%250A::warning,deneme)" in lines[0]
    assert lines[1].startswith("::notice ")


@pytest.mark.parametrize(
    ("option", "prefix"),
    [("", "::error"), ("--bicim=metin", "nested/test_a.py:1"), ("--bicim json", "{")],
)
def test_package_a_action_format_from_subdirectory(repo, option, prefix):
    import shlex

    cwd = repo / "nested"
    cwd.mkdir()
    (cwd / "test_a.py").write_text(SKIP)
    action = (SOURCE.parent / "action.yml").read_text()
    args = shlex.split(action.split("run: |\n", 1)[1].strip())
    result = subprocess.run(
        [sys.executable, *args[1:-1], f"denetle --taban HEAD {option}"],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert result.stdout.startswith(prefix)
    assert "nested/test_a.py" in result.stdout


PLACE = ("ekle", "--ne", "Örnek", "--neden", "Geçici", "--bitis", "7g", "--yer")


@pytest.mark.parametrize(
    ("suffix", "data", "line", "comment"),
    [
        ("py", b"\xef\xbb\xbf@unittest.skip\r\ndef test_a(): pass\r\n", 1, "#"),
        ("py", b"# coding: latin-1\r\nif True:\r\n\tx = '\xe9'  # noqa", 3, "#"),
        ("py", b"if True:\n    x = 1  # noqa\n", 2, "#"),
        ("rs", b"\xef\xbb\xbf#![allow(unused)]\r\n", 1, "//"),
        ("rs", b"#![allow(dead_code)]\n", 1, "//"),
        ("rs", b"    #[ignore]", 1, "//"),
    ],
)
def test_package_a_places_marker_and_preserves_source(
    repo, suffix, data, line, comment
):
    path = repo / f"l:örnek.{suffix}"
    path.write_bytes(data)
    path.chmod(0o751)
    cli(repo, *PLACE, f"{path.name}:{line}")
    written = path.read_bytes()
    bom = b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
    lines = written[len(bom) :].splitlines(keepends=True)
    inserted = lines.pop(line - 1)
    assert bom + b"".join(lines) == data
    assert inserted.endswith(b"\r\n" if b"\r\n" in data else b"\n")
    original_line = lines[line - 1]
    indent = original_line[: len(original_line) - len(original_line.lstrip())]
    assert inserted.startswith(indent + comment.encode() + b" ")
    assert path.stat().st_mode & 0o777 == 0o751
    result = cli(repo, "denetle", "--taban", "HEAD")
    assert "Sahipsiz susturma: 0" in result.stdout


@pytest.mark.parametrize(
    ("filename", "source", "line", "message"),
    [
        ("a.py", 's = """\n# noqa\n"""\n', 2, "işaretsiz susturma yok"),
        ("a.py", "# kalıcı: gerekli\n" + SKIP, 2, "işaretsiz susturma yok"),
        ("a.py", "x = 1 + \\\n    2  # noqa\n", 2, "elle ekle"),
        ("a.py", "x = ( # noqa\n", 1, "elle ekle"),
        ("a.js", "/* başlık\n*/ it.skip('x', f);\n", 2, "elle ekle"),
        (
            "a.jsx",
            "const A = <div>\n{/* eslint-disable-next-line foo */}\n</div>",
            2,
            "elle ekle",
        ),
        ("a.tsx", "<div>\n{ok && test.skip('x')}\n</div>", 2, "elle ekle"),
        ("a.js", "const s = `${f(`\nit.skip('x', g);\n`)}`;", 2, "elle ekle"),
        ("a.ts", "it.skip('test', f);\n", 1, "elle ekle"),
        (
            "a.js",
            "// eslint-disable-next-line no-undef\nit.skip('x', f);",
            2,
            "elle ekle",
        ),
        (
            "a.py",
            "# pylint: disable-next=unused-import\nimport os # noqa\n",
            2,
            "elle ekle",
        ),
        (
            "a.rs",
            "fn a() {}\n  // lint: ignore-next-line\n#[ignore]\n",
            3,
            "elle ekle",
        ),
        ("a.txt", "# noqa\n", 1, "kaynak dosyası seç"),
    ],
)
def test_package_a_rejects_unsafe_placement(repo, filename, source, line, message):
    path = repo / filename
    path.write_text(source)
    result = cli(repo, *PLACE, f"{filename}:{line}", code=2)
    assert message in result.stderr
    assert path.read_text() == source
    assert not (repo / ".simdilik").exists()


def test_package_a_rejects_symlinks_outside_and_exclusions(repo):
    outside = repo.parent / "outside.py"
    outside.write_text(SKIP)
    (repo / "link.py").symlink_to(outside)
    (repo / "alias").symlink_to(repo.parent, target_is_directory=True)
    (repo / "ignored.py").write_text(SKIP)
    (repo / ".gitignore").write_text("ignored.py\n")
    for path in ("link.py", "alias/outside.py", str(outside), "ignored.py"):
        cli(repo, *PLACE, f"{path}:1", code=2)
    assert outside.read_text() == SKIP
    assert not (repo / ".simdilik").exists()


def test_package_a_rolls_back_if_source_write_fails(repo, monkeypatch, capsys):
    from simdilik import placement
    from simdilik.cli import main

    monkeypatch.chdir(repo)
    path = repo / "sample.py"
    path.write_text(SKIP)

    def fail_replace(temporary, destination):
        assert temporary.is_file()
        assert destination == path
        assert len(list((repo / ".simdilik").glob("*.toml"))) == 1
        raise OSError("ikinci yazma başarısız")

    monkeypatch.setattr(placement.os, "replace", fail_replace)
    assert main([*PLACE, "sample.py:1"]) == 2
    assert "ikinci yazma başarısız" in capsys.readouterr().err
    assert path.read_text() == SKIP
    assert not list(repo.glob(".simdilik*"))


def test_package_a_pre_commit_hook_sees_unstaged_changes(repo):
    import shlex

    hook = (SOURCE.parent / ".pre-commit-hooks.yaml").read_text()
    entry = next(
        line.strip().removeprefix("entry: ")
        for line in hook.splitlines()
        if line.strip().startswith("entry: ")
    )
    (repo / "sample.py").write_text("def test_example(): pass\n")
    git(repo, "add", "sample.py")
    (repo / "sample.py").write_text(SKIP)
    assert "Yeni sahipsiz" in cli(repo, *shlex.split(entry)[1:], code=1).stdout


def test_package_a_read_only_source(repo):
    path = repo / "sample.py"
    path.write_text(SKIP)
    path.chmod(0o444)
    assert "yazma izni" in cli(repo, *PLACE, "sample.py:1", code=2).stderr
    assert path.read_text() == SKIP
    assert not (repo / ".simdilik").exists()


def test_v1_placement_ignores_access_time(repo, monkeypatch):
    from simdilik import placement

    source = repo / "sample.py"
    source.write_text("import os  # noqa: F401\n")
    scan = placement.scan

    def scan_after_read(*args):
        status = source.stat()
        os.utime(source, ns=(status.st_atime_ns + 10**9, status.st_mtime_ns))
        return scan(*args)

    monkeypatch.setattr(placement, "scan", scan_after_read)
    monkeypatch.chdir(repo)
    args = ["ekle", "--ne", "Ek", "--neden", "Ek", "--bitis", "14g"]
    assert main([*args, "--sahip", "Ekip", "--yer", "sample.py:1"]) == 0
    assert source.read_text().startswith("# şimdilik(")


@pytest.mark.parametrize("step", ["link", "replace"])
def test_package_a_interrupt_before_source_replacement(repo, monkeypatch, step):
    from simdilik.cli import main

    monkeypatch.chdir(repo)
    path = repo / "sample.py"
    path.write_text(SKIP)
    operation = getattr(os, step)

    def interrupt(source, destination):
        if step == "link":
            operation(source, destination)
        assert len(list((repo / ".simdilik").glob("*.toml"))) == 1
        raise KeyboardInterrupt

    monkeypatch.setattr(os, step, interrupt)
    with pytest.raises(KeyboardInterrupt):
        main([*PLACE, "sample.py:1"])
    assert path.read_text() == SKIP
    assert set(repo.iterdir()) == {path, repo / ".git"}


def test_package_a_lock_recovery_message(repo):
    from hashlib import sha256

    path = repo / "sample.py"
    path.write_text(SKIP)
    lock = repo / f".simdilik-{sha256(b'sample.py').hexdigest()}.lock"
    lock.touch()
    error = cli(repo, *PLACE, "sample.py:1", code=2).stderr
    assert lock.name in error and "sil" in error and "yeniden dene" in error
    assert lock.exists() and path.read_text() == SKIP
    assert not (repo / ".simdilik").exists()


def test_package_a_absolute_path_through_parent_alias(repo):
    alias = repo.parent / f"{repo.name}-alias"
    alias.symlink_to(repo.parent, target_is_directory=True)
    path = repo / "sample.py"
    path.write_text(SKIP)
    cli(repo, *PLACE, f"{alias / repo.name / path.name}:1")
    assert path.read_text().startswith("# şimdilik(")


def test_package_a_nfd_path(repo):
    import unicodedata

    path = repo / "örnek.py"
    path.write_text(SKIP)
    git(repo, "add", path.name)
    name = unicodedata.normalize("NFD", path.name)
    if not (repo / name).exists():
        pytest.skip("Dosya sistemi Unicode normalleştirmesi yapmıyor.")
    cli(repo, *PLACE, f"{name}:1")
    assert path.read_text().startswith("# şimdilik(")


def test_package_a_next_line_directive_crlf(repo):
    path = repo / "sample.py"
    original = b"# noinspection PyUnusedImports\r\nimport os  # noqa\r\n"
    path.write_bytes(original)
    assert "elle ekle" in cli(repo, *PLACE, "sample.py:2", code=2).stderr
    assert path.read_bytes() == original
    assert not (repo / ".simdilik").exists()


@pytest.mark.parametrize(
    ("suffix", "prefix", "target"),
    [
        (
            "py",
            '# /// script\n# requires-python = ">=3.11"\n',
            "# dependencies = []  # noqa: E501\n# ///\nprint(1)\n",
        ),
        (
            "py",
            "import subprocess\n# nosemgrep: kural\n",
            "subprocess.run(x, shell=True)  # nosec\n",
        ),
        ("py", "  # Açıklama\n", SKIP),
        ("rs", "// nosemgrep\n", "#[allow(unused)]\n"),
        ("rs", "/* açıklama\n   son satır */\n", "#[ignore]\n"),
        ("rs", "/* açıklama\n/// son satır */\n", "#[ignore]\n"),
        ("rs", "/* bir */ /* iki */\n", "#[ignore]\n"),
        ("rs", "//// bölüm\n", "#[ignore]\n"),
    ],
)
def test_package_a_comment_only_previous_line(repo, suffix, prefix, target):
    path = repo / f"sample.{suffix}"
    original = (prefix + target).encode()
    path.write_bytes(original)
    number = len(prefix.splitlines()) + 1
    result = cli(repo, *PLACE, f"{path.name}:{number}", code=2)
    assert "elle ekle" in result.stderr
    assert path.read_bytes() == original
    assert not (repo / ".simdilik").exists()


@pytest.mark.parametrize(
    ("suffix", "prefix", "target"),
    [
        ("rs", "    /// Açıklama\n", "#[ignore]\n"),
        ("rs", "//! Modül\n", "#![allow(unused)]\n"),
        ("rs", "fn a() {} /* açıklama */\n", "#[ignore]\n"),
        ("py", "x = 1  # açıklama\n", SKIP),
        ("py", "# açıklama\n\n", SKIP),
    ],
)
def test_package_a_allows_doc_comments_and_code(repo, suffix, prefix, target):
    path = repo / f"sample.{suffix}"
    path.write_text(prefix + target)
    number = len(prefix.splitlines()) + 1
    cli(repo, *PLACE, f"{path.name}:{number}")
    assert path.read_text().startswith(prefix)
    assert "Sahipsiz susturma: 0" in cli(repo, "denetle").stdout


def test_package_a_symlink_loop_outside_root(repo):
    loop = repo.parent / f"{repo.name}-loop"
    loop.symlink_to(loop, target_is_directory=True)
    try:
        result = cli(repo, *PLACE, f"{loop}/sample.py:1", code=2)
    finally:
        loop.unlink()
    assert "döngüsel" in result.stderr and "Traceback" not in result.stderr
    assert not (repo / ".simdilik").exists()


@pytest.mark.parametrize("version", ["v0.1.0", "v0.2.0", "v0.3.0"])
def test_v1_reads_archived_records(repo, version):
    fixtures = Path(__file__).parent / "fixtures" / version
    directory = repo / ".simdilik"
    directory.mkdir()
    opened = next((fixtures / "acik").glob("*.toml"))
    closed = next((fixtures / "kapali").glob("*.toml"))
    for record in (opened, closed):
        (directory / record.name).write_bytes(record.read_bytes())
    source = fixtures / "acik" / "ornek.py.txt"
    marker = (
        source.read_text(encoding="utf-8").splitlines()[0]
        if source.exists()
        else (f"# simdilik({opened.stem}): örnek")
    )
    (repo / "ornek.py").write_text(f"{marker}\n{SKIP}", encoding="utf-8")
    commit(repo)

    for args in ((), ("--taban", "HEAD")):
        result = cli(repo, "denetle", "--bicim", "json", *args)
        audit = json.loads(result.stdout)
        assert result.stderr == ""
        assert audit["ihlaller"] == audit["uyarilar"] == []
        assert audit["sahipsiz"] == 0
    result = cli(repo, "liste", "--json")
    assert result.stderr == ""
    [row] = json.loads(result.stdout)
    assert row == {
        "id": opened.stem,
        "ne": "Testi geçici atla",
        "neden": "Örnek gerekçe",
        "sahip": "Bakım Ekibi",
        "bitis": "2027-01-26",
        "geciken_gun": max(
            0,
            (
                datetime.now(UTC).date() - datetime.fromisoformat("2027-01-26").date()
            ).days,
        ),
        "uzatma_sayisi": 1,
        "yerler": [{"dosya": "ornek.py", "satir": 1}],
        "bedel": "Ek denetim",
    }
    result = cli(repo, "rapor", "--json")
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "acik": 1,
        "geciken": int(row["geciken_gun"] > 0),
        "kapanan": 1,
        "kapanma_suresi_ortanca_gun": 0,
        "uzatilan": 2,
        "uc_ve_uzeri_uzatilan": 0,
    }


def test_v1_json_schema_and_exit_codes(repo):
    args = ("denetle", "--bicim", "json", "--taban", "HEAD")
    result = cli(repo, *args)
    empty = {
        "surum_bicimi": 1,
        "ihlaller": [],
        "uyarilar": [],
        "bilgiler": [],
        "sahipsiz": 0,
        "suresi_dolan": 0,
    }
    assert json.loads(result.stdout) == empty
    assert result.stderr == ""

    (repo / "new.py").write_text(SKIP)
    (repo / "broken.py").write_text("x = (\n")
    (repo / "simdilik.toml").write_text('haric = ["vendor/"]\n')
    result = cli(repo, *args, code=1)
    payload = json.loads(result.stdout)
    assert payload.keys() == empty.keys()
    assert payload["surum_bicimi"] == 1
    assert type(payload["sahipsiz"]) is type(payload["suresi_dolan"]) is int
    assert payload["sahipsiz"] == 1
    assert result.stderr == ""
    for category, location in (
        ("ihlaller", ("new.py", 1)),
        ("uyarilar", ("broken.py", 1)),
        ("bilgiler", (None, None)),
    ):
        [row] = payload[category]
        assert row.keys() == {"dosya", "satir", "mesaj", "cozum"}
        assert (row["dosya"], row["satir"]) == location
        assert isinstance(row["mesaj"], str) and row["mesaj"]
        assert (
            isinstance(row["cozum"], str)
            if category == "ihlaller"
            else row["cozum"] is None
        )

    result = cli(repo, "sahipsiz", "--json")
    assert json.loads(result.stdout) == [
        {
            "dosya": "new.py",
            "satir": 1,
            "metin": "@pytest.mark.skip",
            "yas_gun": None,
            "turler": ["test"],
        }
    ]
    result = cli(repo, "denetle", "--bicim", "json", "--taban", "olmayan-ref", code=2)
    assert result.stdout == ""
    assert result.stderr.startswith("Hata:")


def test_v1_version_outside_repository(tmp_path):
    result = cli(tmp_path, "--version")
    assert result.stdout == "simdilik 1.0.0\n"
    assert result.stderr == ""


@pytest.mark.parametrize("offset", [-1, 0])
def test_v1_daily_single_line(repo, offset):
    title = "Örnek\r\n::uyarı\t\x1b[31mRenk\x07\x9b0m\u2028Son"
    cli(repo, "ekle", "--ne", title, "--neden", "Geçici", "--bitis", "0g")
    if offset < 0:
        record = next((repo / ".simdilik").glob("*.toml"))
        today = datetime.now(UTC).date()
        record.write_text(
            record.read_text().replace(str(today), str(today + timedelta(days=offset)))
        )
    result = cli(repo, "gunluk", code=int(offset < 0))
    [line] = result.stdout.splitlines()
    assert line.startswith("Geciken" if offset < 0 else "Yaklaşan")
    assert line.endswith("Örnek ::uyarı [31mRenk 0m Son")
    assert result.stderr == ""


@pytest.mark.parametrize("suffix", ["", "  # açıklama"])
def test_v1_hash_at_end_of_python_string(repo, suffix):
    path = repo / "sample.py"
    prefix = f's = """a\n# b"""{suffix}\n'
    path.write_text(prefix + SKIP)
    cli(repo, *PLACE, "sample.py:3")
    assert path.read_text().startswith(prefix + "# şimdilik(")
    assert cli(repo, "denetle", "--taban", "HEAD").stdout == "Sahipsiz susturma: 0\n"


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
@pytest.mark.parametrize("step", ["link", "replace", "ignored", "second"])
def test_v1_placement_signal(repo, signame, step):
    import signal

    if not hasattr(signal, signame):
        pytest.skip(f"{signame} desteklenmiyor")
    path = repo / "sample.py"
    path.write_text(SKIP)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os
import signal
import sys
from simdilik.cli import main

signame, step, *args = sys.argv[1:]
first = getattr(signal, signame)
signal.signal(first, signal.SIG_IGN if step == "ignored" else signal.SIG_DFL)
if step == "second":
    second = signal.SIGTERM if signame == "SIGHUP" else signal.SIGHUP
    signal.signal(second, signal.SIG_DFL)
    unlink = os.unlink
    def interrupt_rollback(path, *args, **kwargs):
        if str(path).endswith(".toml") and not kwargs:
            os.kill(os.getpid(), second)
        return unlink(path, *args, **kwargs)
    os.unlink = interrupt_rollback

operation_name = "replace" if step == "replace" else "link"
operation = getattr(os, operation_name)
def interrupt(*paths):
    operation(*paths)
    os.kill(os.getpid(), first)

setattr(os, operation_name, interrupt)
raise SystemExit(main(args))
""",
            signame,
            step,
            *PLACE,
            "sample.py:1",
        ],
        cwd=repo,
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    if step == "ignored":
        assert result.returncode == 0 and result.stdout.startswith("şimdilik(")
    else:
        assert result.returncode == -getattr(signal, signame), result.stderr
        assert result.stdout == ""
    assert result.stderr == ""
    expected_paths = {path, repo / ".git"}
    if step in {"link", "second"}:
        assert path.read_text() == SKIP
    else:
        expected_paths.add(repo / ".simdilik")
        assert path.read_text().startswith("# şimdilik(")
        assert len(list((repo / ".simdilik").iterdir())) == 1
        cli(repo, "denetle", "--taban", "HEAD")
    assert set(repo.iterdir()) == expected_paths


def test_v1_measurement_isolates_git_environment(repo, tmp_path_factory, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE.parent))
    from scripts import olc

    head = git(repo, "rev-parse", "HEAD").stdout
    index = (repo / ".git/index").read_bytes()
    target = tmp_path_factory.mktemp("measurement")
    monkeypatch.setattr(olc, "COUNT", 2)
    with monkeypatch.context() as env:
        env.setenv("GIT_DIR", str(repo / ".git"))
        env.setenv("GIT_WORK_TREE", str(repo))
        env.setenv("GIT_INDEX_FILE", str(repo / ".git/index"))
        env.setenv("GIT_CONFIG_COUNT", "invalid")
        olc.measure(SOURCE, target)
    assert git(repo, "rev-parse", "HEAD").stdout == head
    assert (repo / ".git/index").read_bytes() == index
    assert len(git(target, "ls-files").stdout.splitlines()) == 2


def test_v1_options_and_record_bytes(repo):
    path = repo / "test.py"
    path.write_text(SKIP)
    cli(repo, *PLACE, "test.py:1", "--sahip", "Ekip", "--bedel", "Ek iş")
    record = next((repo / ".simdilik").glob("*.toml"))
    today = datetime.now(UTC).date()
    expected = (
        f'id = "{record.stem}"\nne = "Örnek"\nneden = "Geçici"\nsahip = "Ekip"\n'
        f'acildi = {today}\nbitis = {today + timedelta(days=7)}\nbedel = "Ek iş"\n'
    )
    assert record.read_bytes() == expected.encode()
    assert cli(repo, "gunluk", "--yaklasan", "1").stdout == ""
    assert record.stem in cli(repo, "gunluk", "--yaklasan", "7").stdout
    assert json.loads(cli(repo, "sahipsiz", "--tur", "test", "--json").stdout) == []
    assert (
        json.loads(cli(repo, "denetle", "--bicim", "json", "--taban", "HEAD").stdout)[
            "ihlaller"
        ]
        == []
    )

    cli(
        repo,
        "uzat",
        record.stem,
        "--bitis",
        "30g",
        "--neden",
        "Ek süre",
        "--kim",
        "Bakım",
    )
    extension = (
        f"\n[[uzatma]]\ntarih = {today}\nyeni_bitis = {today + timedelta(days=30)}\n"
        'kim = "Bakım"\nneden = "Ek süre"\n'
    )
    assert record.read_bytes() == (expected + extension).encode()
    path.unlink()
    cli(repo, "kapat", record.stem, "--kim", "Test", "--sonuc", "Bitti")
    closure = f'kapandi = {today}\nkapatan = "Test"\nsonuc = "Bitti"\n'
    assert record.read_bytes() == (expected + closure + extension).encode()


def test_v1_preserves_unknown_fields(repo):
    identifier, path = add(repo)
    cli(repo, "uzat", identifier, "--neden", "Ek süre", "--bitis", "30g")
    extra = r"""
"yeni.alan" = ["a\nb\u007f", 12, -0.25, true, 12:30:45.123, 2020-01-01,
               2020-01-01T12:30:00, 2020-01-01T12:30:00+03:00, -inf, [], {}]
[bilgi]
"özel\"ad" = { "" = [false, { x = "ş" }] }
[[grup]]
ad = "bir"
[[grup]]
ad = "iki"
"""
    text = path.read_text().replace("[[uzatma]]", extra + "[[uzatma]]")
    text += extra.replace("[bilgi]", "[uzatma.bilgi]").replace(
        "[[grup]]", "[[uzatma.grup]]"
    )
    path.write_text(text)
    old = tomllib.loads(text)
    (repo / "sample.py").unlink()
    for args in (
        ("uzat", identifier, "--neden", "Ek", "--bitis", "60g"),
        ("kapat", identifier),
    ):
        cli(repo, *args)
        new = tomllib.loads(path.read_text())
        assert len(new["uzatma"]) == 2
        assert new["uzatma"][0] == old["uzatma"][0]
        assert all(new[key] == value for key, value in old.items() if key != "uzatma")


@pytest.mark.parametrize("command", ["uzat", "kapat"])
def test_v1_unsafe_update_preserves_file(repo, command):
    identifier, path = add(repo)
    (repo / "sample.py").unlink()
    original = (
        path.read_bytes()
        + b'yeni = "'
        + b"x" * (999_990 - path.stat().st_size - 10)
        + b'"\n'
    )
    path.write_bytes(original)
    before = file_state(path.stat())
    args = ["--neden", "Ek", "--bitis", "30g"] if command == "uzat" else []
    assert "1 MB" in cli(repo, command, identifier, *args, code=2).stderr
    assert file_state(path.stat()) == before
    assert path.read_bytes() == original


def test_v1_daily_bidi_controls(repo):
    controls = (
        "\u061c\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
    )
    title = f"İş{controls}lem 👩‍💻 c\u0327"
    cli(repo, "ekle", "--ne", title, "--neden", "Geçici", "--bitis", "0g")
    assert cli(repo, "gunluk").stdout.endswith("İşlem 👩‍💻 c\u0327\n")
