import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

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
