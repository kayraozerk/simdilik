import json
import os
import re
import secrets
import stat
import tomllib
from contextlib import contextmanager
from datetime import date, time, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .repository import MAX_SIZE, RECORD_DIR, UsageError

ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
ID_PATTERN = f"[{ALPHABET}]{{4}}"
FIELDS = ("id", "ne", "neden", "sahip", "acildi", "bitis", "bedel")
CLOSURE = ("kapandi", "kapatan", "sonuc")
EXTENSION = ("tarih", "yeni_bitis", "kim", "neden")


def record_path(identifier):
    return f"{RECORD_DIR}/{identifier}.toml"


def new_id(directory):
    while True:
        identifier = "".join(secrets.choice(ALPHABET) for _ in range(4))
        if not os.path.lexists(directory / record_path(identifier)):
            return identifier


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} boş olmayan bir metin olmalı.")


def require_date(value, field):
    if type(value) is not date:
        raise ValueError(f"{field} YYYY-AA-GG biçiminde bir tarih olmalı.")


def validate_record(path, record):
    for field in ("id", "ne", "neden", "sahip"):
        require_text(record.get(field), field)
    identifier = record["id"]
    if not re.fullmatch(ID_PATTERN, identifier) or path != record_path(identifier):
        raise ValueError("Kimlik geçersiz veya dosya adıyla uyuşmuyor.")
    for field in ("acildi", "bitis"):
        require_date(record.get(field), field)
    if record["bitis"] < record["acildi"]:
        raise ValueError("Bitiş, açılış tarihinden önce olamaz.")
    if "bedel" in record and not isinstance(record["bedel"], str):
        raise ValueError("bedel metin olmalı.")

    extensions = record.get("uzatma", [])
    if not isinstance(extensions, list):
        raise ValueError("uzatma bir tablo dizisi olmalı.")
    previous_end = record["bitis"]
    previous_date = record["acildi"]
    for extension in extensions:
        if not isinstance(extension, dict):
            raise ValueError("Her uzatma bir tablo olmalı.")
        for field in ("tarih", "yeni_bitis"):
            require_date(extension.get(field), field)
        for field in ("kim", "neden"):
            require_text(extension.get(field), field)
        changed, deadline = extension["tarih"], extension["yeni_bitis"]
        if changed < previous_date or deadline <= max(previous_end, changed):
            raise ValueError("Uzatmanın tarihi veya yeni bitişi geçersiz.")
        previous_date, previous_end = changed, deadline

    if any(field in record for field in CLOSURE):
        require_date(record.get("kapandi"), "kapandi")
        require_text(record.get("kapatan"), "kapatan")
        if not isinstance(record.get("sonuc"), str):
            raise ValueError("sonuc metin olmalı.")
        if record["kapandi"] < previous_date:
            raise ValueError("Kapanış, açılıştan veya son uzatmadan önce olamaz.")
    return record


def deadline(record):
    extensions = record.get("uzatma", [])
    return extensions[-1]["yeni_bitis"] if extensions else record["bitis"]


def parse_deadline(value, today):
    try:
        if re.fullmatch(r"[0-9]+g", value):
            return today + timedelta(days=int(value[:-1]))
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            return date.fromisoformat(value)
    except (ValueError, OverflowError):
        pass
    raise UsageError("Bitişi YYYY-AA-GG veya 14g biçiminde yaz.")


def toml_value(value):
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (bool, int, float)):
        return str(value).lower()
    if isinstance(value, list):
        return "[" + ", ".join(map(toml_value, value)) + "]"
    if isinstance(value, dict):
        items = (f"{toml_value(k)} = {toml_value(v)}" for k, v in value.items())
        return "{" + ", ".join(items) + "}"
    raise UsageError("Kayıt değeri TOML olarak yazılamıyor.")


def table_lines(table, fields, *, skip=None):
    for field in fields:
        if field in table:
            yield f"{field} = {toml_value(table[field])}"
    for key, value in table.items():
        if key not in fields and key != skip:
            yield f"{toml_value(key)} = {toml_value(value)}"


def record_bytes(record):
    try:
        lines = list(table_lines(record, FIELDS + CLOSURE, skip="uzatma"))
        for extension in record.get("uzatma", []):
            lines.extend(("", "[[uzatma]]"))
            lines.extend(table_lines(extension, EXTENSION))
        text = "\n".join(lines) + "\n"
        content = text.encode("utf-8")
        if len(content) > MAX_SIZE:
            raise UsageError("Kayıt 1 MB sınırını aşıyor.")
        tomllib.loads(text)
        return content
    except (ValueError, RecursionError, OverflowError) as error:
        raise UsageError("Kayıt güvenle TOML olarak yazılamıyor.") from error


def write_record(root, record, *, create=False, source_edit=None):
    relative_path = record_path(record["id"])
    validate_record(relative_path, record)
    path = root / relative_path
    if path.is_symlink() or path.parent.is_symlink():
        raise UsageError("Simgesel bağlantı üzerinden kayıt yazılamaz.")
    content = record_bytes(record)
    path.parent.mkdir(exist_ok=True)
    if create:
        with TemporaryDirectory(dir=path.parent) as directory:
            temporary = Path(directory) / path.name
            temporary.write_bytes(content)
            try:
                os.link(temporary, path)
                if source_edit:
                    os.replace(*source_edit)
            except (OSError, KeyboardInterrupt):
                # A signal can arrive just after either filesystem operation.
                if (
                    source_edit
                    and source_edit[0].exists()
                    and path.exists()
                    and temporary.samefile(path)
                ):
                    path.unlink()
                raise
    else:
        with staged_file(path, content, stat.S_IMODE(path.stat().st_mode)) as temporary:
            os.replace(temporary, path)
    return path


@contextmanager
def staged_file(path, content, mode):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temporary.chmod(mode)
            yield temporary
        finally:
            temporary.unlink(missing_ok=True)
