import re
import tomllib
from dataclasses import dataclass

from .repository import MAX_SIZE, SETTINGS_FILE, UsageError

TYPES = ("test", "lint", "tip", "kapsam", "guvenlik")


def path_pattern(value):
    if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", value):
        raise ValueError("haric değeri denetim karakteri içeremez.")
    if (
        not value.strip()
        or value.startswith("/")
        or re.match(r"^[a-zA-Z]:", value)
        or "\\" in value
        or ".." in value.split("/")
    ):
        raise ValueError(f"haric değeri depo köküne göre bir yol olmalı: {value!r}")
    value = re.sub(r"^(?:\./)+", "", value)
    if not value:
        return ["**"]
    parts = re.findall(r"\*\*/|\*\*|\*|[^*]+", value.removesuffix("/"))
    if value.endswith("/"):
        parts.extend(["/", "**"])
    return parts


def matches(parts, path):
    # Track reachable offsets once per token instead of backtracking over stars.
    offsets = {0}
    for part in parts:
        if not offsets:
            return False
        if part == "**":
            offsets = set(range(min(offsets), len(path) + 1))
        elif part == "**/":
            offsets.update(
                i + 1 for i in range(min(offsets), len(path)) if path[i] == "/"
            )
        elif part == "*":
            for i in range(min(offsets), len(path)):
                if i in offsets and path[i] != "/":
                    offsets.add(i + 1)
        else:
            offsets = {i + len(part) for i in offsets if path.startswith(part, i)}
    return len(path) in offsets


@dataclass(frozen=True)
class Settings:
    excluded: tuple[str, ...] = ()
    types: frozenset[str] = frozenset(TYPES)
    patterns: tuple[list[str], ...] = ()

    def includes(self, path):
        return "node_modules" not in path.split("/")[:-1] and not any(
            matches(pattern, path) for pattern in self.patterns
        )


def parse_settings(data):
    try:
        if data is None or len(data) > MAX_SIZE:
            raise ValueError("Ayar normal bir dosya ve en fazla 1 MB olmalı.")
        values = tomllib.loads(data.decode("utf-8"))
        unknown = values.keys() - {"haric", "turler"}
        if unknown:
            raise ValueError(f"Bilinmeyen ayar: {', '.join(sorted(unknown))}")
        for key, value in values.items():
            if not isinstance(value, list) or not all(
                isinstance(item, str) and (key == "haric" or item.strip())
                for item in value
            ):
                raise ValueError(
                    f"{key} boş olmayan metinlerden oluşan bir liste olmalı."
                )
        types = frozenset(values.get("turler", TYPES))
        if unknown_types := types - set(TYPES):
            raise ValueError(f"Bilinmeyen tür: {', '.join(sorted(unknown_types))}")
        excluded = tuple(dict.fromkeys(values.get("haric", [])))
        return Settings(excluded, types, tuple(map(path_pattern, excluded)))
    except tomllib.TOMLDecodeError as error:
        raise UsageError(f"{SETTINGS_FILE}: TOML sözdizimi geçersiz.") from error
    except UnicodeError as error:
        raise UsageError(f"{SETTINGS_FILE}: UTF-8 olarak okunamadı.") from error
    except (ValueError, RecursionError) as error:
        detail = str(error) if isinstance(error, ValueError) else "TOML çok derin."
        raise UsageError(f"{SETTINGS_FILE}: {detail}") from error
