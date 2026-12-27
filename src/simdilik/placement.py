import ast
import codecs
import io
import os
import re
import signal
import stat
import threading
import tokenize
import unicodedata
from contextlib import contextmanager, suppress
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from .records import staged_file, write_record
from .repository import RECORD_DIR, UsageError
from .scanner import (
    JAVASCRIPT,
    PYTHON,
    c_regions,
    scan,
    supported,
    without_regions,
)

MANUAL = "İşaret güvenle eklenemedi. Yerini kontrol et, --yer olmadan kayıt aç ve işareti elle ekle."


def source_location(repo, settings, location):
    filename, separator, number = location.rpartition(":")
    if not filename or not separator or not re.fullmatch(r"[1-9][0-9]*", number):
        raise UsageError("--yer için dosya:satır biçimini ve pozitif bir satır yaz.")

    requested = Path.cwd() / filename
    if requested.suffix in JAVASCRIPT:
        raise UsageError("JS/TS için --yer desteklenmiyor. " + MANUAL)
    if not requested.is_relative_to(repo.root):
        # Only resolve aliases above the repository, e.g. /tmp on macOS.
        for parent in reversed(requested.parents):
            try:
                resolved = parent.resolve(strict=True)
            except (RuntimeError, OSError) as error:
                raise UsageError(
                    "Yol çözülemedi. Klasörleri ve döngüsel simgesel bağlantıları kontrol et."
                ) from error
            if resolved == repo.root:
                requested = repo.root / requested.relative_to(parent)
                break
        else:
            raise UsageError("Kaynak dosya depo içinde olmalı.")
    target = repo.root
    for part in requested.relative_to(repo.root).parts:
        target = target.parent if part == ".." else target / part
        if not target.is_relative_to(repo.root):
            raise UsageError("Kaynak dosya depo içinde olmalı.")
        if target.is_symlink():
            raise UsageError("Simgesel bağlantı üzerinden kaynak dosya yazılamaz.")

    relative = target.relative_to(repo.root).as_posix()
    if not supported(relative) or not target.is_file():
        raise UsageError("Desteklenen normal bir kaynak dosyası seç.")
    files = repo.files()
    if relative not in files:
        normalized = unicodedata.normalize("NFC", relative)
        if normalized in files and target.samefile(repo.root / normalized):
            relative = normalized
    if not settings.includes(relative) or relative not in files:
        raise UsageError("Kaynak dosya tarama kapsamında olmalı.")
    return repo.root / relative, relative, int(number)


def source_edit(data, number, suffix, identifier):
    python = suffix in PYTHON
    bom = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
    body = data[len(bom) :]
    endings = list(re.finditer(rb"\r\n|\r|\n" if python else rb"\r?\n", body))
    start = endings[number - 2].end() if number > 1 else 0
    ending = endings[min(number - 1, len(endings) - 1)][0] if endings else b"\n"
    if number > 1:
        previous = body[endings[number - 3].end() if number > 2 else 0 : start]
    elif body.startswith(b"#!") and (python or not body.startswith(b"#![")):
        raise UsageError(MANUAL)

    if python:
        indent = re.match(rb"[ \t\f]*", body[start:])[0]
    else:
        indent = re.match(r"[^\S\r\n\u2028\u2029]*", body[start:].decode("utf-8"))[
            0
        ].encode("utf-8")
    encoding = (
        tokenize.detect_encoding(io.BytesIO(data).readline)[0] if python else "utf-8"
    )
    label = f"şimdilik({identifier}):"
    source_encoding = "utf-8" if encoding == "utf-8-sig" else encoding
    try:
        marker = label.encode(source_encoding)
    except UnicodeEncodeError:
        marker = f"simdilik({identifier}):".encode(source_encoding)
    comment = b"# " if python else b"// "
    updated = bom + body[:start] + indent + comment + marker + ending + body[start:]
    if python:
        try:
            before = ast.parse(data)
            after = ast.parse(updated)
            after_encoding = tokenize.detect_encoding(io.BytesIO(updated).readline)[0]
            if number > 1 and previous.lstrip().startswith(b"#"):
                source = data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
                tokens = tokenize.generate_tokens(io.StringIO(source).readline)
                if any(
                    token.type == tokenize.COMMENT
                    and token.start[0] == number - 1
                    and not token.line[: token.start[1]].strip()
                    for token in tokens
                ):
                    raise UsageError(MANUAL)
        except (
            SyntaxError,
            UnicodeError,
            LookupError,
            RecursionError,
            tokenize.TokenError,
        ) as error:
            raise UsageError(MANUAL) from error
        if after_encoding != encoding or ast.dump(before) != ast.dump(after):
            raise UsageError(MANUAL)
    else:
        source = updated.decode("utf-8-sig")
        prefix = body[:start].decode("utf-8")
        offset = len(prefix) + len(indent.decode("utf-8"))
        line = previous.decode("utf-8") if number > 1 else ""
        line_start = len(prefix) - len(line)
        comments = []
        for position, end, is_comment in c_regions(source, javascript=False):
            if position == offset and is_comment:
                break
            if not is_comment or end <= line_start or position >= len(prefix):
                continue
            if re.match(r"//(?:/(?!/)|!)", source[position : position + 4]):
                continue
            comments.append((max(0, position - line_start), end - line_start))
        else:
            raise UsageError(MANUAL)
        if comments and not without_regions(line, comments).strip():
            raise UsageError(MANUAL)
    return updated


@contextmanager
def placement_signals():
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    handlers = {}
    interrupted = None

    def interrupt(signum, frame):
        nonlocal interrupted
        if interrupted is None:
            interrupted = signum
            raise KeyboardInterrupt

    try:
        for signum in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
            if signum is not None and signal.getsignal(signum) != signal.SIG_IGN:
                handlers[signum] = signal.signal(signum, interrupt)
        yield
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
        if interrupted is not None:
            # Finish rollback and release the lock before restoring signal exit status.
            signal.raise_signal(interrupted)


def file_state(status):
    # Reading a file may change its access time, so leave that out.
    return status.st_ino, status.st_mode, status.st_size, status.st_mtime_ns


def add_at_location(repo, settings, location, record):
    path, relative, number = source_location(repo, settings, location)
    original = repo.read(relative)
    original_stat = path.stat()
    if not original_stat.st_mode & 0o222 or not os.access(path, os.W_OK):
        raise UsageError("Kaynak dosyaya yazma izni yok.")
    before = scan(relative, original)
    target = next(
        (item for item in before.suppressions if item.line == number and item.unowned),
        None,
    )
    if target is None:
        raise UsageError("Bu satırda tarayıcının gördüğü işaretsiz susturma yok.")
    if before.warning:
        raise UsageError(MANUAL)

    identifier = record["id"]
    updated = source_edit(original, number, path.suffix, identifier)
    after = scan(relative, updated)
    bound = replace(target, line=number + 1, identifiers=(identifier,))
    if (
        after.warning
        or bound not in after.suppressions
        or sum(marker.identifier == identifier for marker in after.markers) != 1
    ):
        raise UsageError(MANUAL)

    with placement_signals(), source_lock(path):
        if (
            source_location(repo, settings, location)[0] != path
            or file_state(path.stat()) != file_state(original_stat)
            or repo.read(relative) != original
        ):
            raise UsageError("Kaynak dosya değişti. --yer ile yeniden dene.")
        directory = repo.root / RECORD_DIR
        directory_existed = directory.exists()
        try:
            with staged_file(
                path, updated, stat.S_IMODE(original_stat.st_mode)
            ) as temporary:
                write_record(
                    repo.root, record, create=True, source_edit=(temporary, path)
                )
        except (OSError, KeyboardInterrupt):
            if not directory_existed:
                with suppress(OSError):
                    directory.rmdir()
            raise


@contextmanager
def source_lock(path):
    # Serialize edits to the same path, including edits started before replacement.
    lock = path.with_name(
        f".simdilik-{sha256(os.fsencode(path.name)).hexdigest()}.lock"
    )
    try:
        lock.open("x").close()
    except FileExistsError as error:
        raise UsageError(
            f"Kilit dosyası var: {lock}. Başka bir ekleme işlemi sürmüyorsa kilit dosyasını sil ve yeniden dene."
        ) from error
    try:
        yield
    finally:
        lock.unlink()
