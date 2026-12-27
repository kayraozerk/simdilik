import json
import sys
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .records import deadline, record_path, validate_record
from .repository import MAX_SIZE, SETTINGS_FILE, UsageError, is_record
from .scanner import scan, supported
from .settings import TYPES, Settings, parse_settings


@dataclass(frozen=True)
class Diagnostic:
    description: str
    path: str | None = None
    line: int | None = None
    remedy: str = ""

    def text(self):
        location = f"{self.path}:{self.line}  " if self.path is not None else ""
        remedy = f"  {self.remedy}" if self.remedy else ""
        return f"{location}{self.description}{remedy}"

    def row(self):
        return {
            "dosya": self.path,
            "satir": self.line,
            "mesaj": self.description,
            "cozum": self.remedy or None,
        }

    def annotate(self, level):
        properties = {}
        if self.path is not None:
            properties.update(file=self.path, line=str(self.line))
        properties["title"] = {"error": "İhlal", "warning": "Uyarı", "notice": "Bilgi"}[
            level
        ]
        fields = ",".join(
            f"{key}={github_escape(value, property_value=True)}"
            for key, value in properties.items()
        )
        message = "  ".join(filter(None, (self.description, self.remedy)))
        print(f"::{level} {fields}::{github_escape(message)}")


def github_escape(value, *, property_value=False):
    value = value.encode("utf-8", errors="backslashreplace").decode("utf-8")
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


@dataclass(frozen=True)
class Issue:
    path: str
    line: int
    description: str
    remedy: str
    identity: tuple

    def diagnostic(self):
        return Diagnostic(self.description, self.path, self.line, self.remedy)


@dataclass
class Snapshot:
    settings: Settings = field(default_factory=Settings)
    stored_settings: Settings | None = None
    records: dict = field(default_factory=dict)
    record_files: dict = field(default_factory=dict)
    markers: list = field(default_factory=list)
    suppressions: list = field(default_factory=list)
    format_issues: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    scopes_by_file: dict = field(default_factory=dict)

    def scans(self, path):
        return is_record(path) or (supported(path) and self.settings.includes(path))

    def unowned(self, types=None):
        selected = self.settings.types if types is None else self.settings.types & types
        return [
            item
            for item in self.suppressions
            if item.unowned and not selected.isdisjoint(item.types)
        ]

    def read_record(self, path, data):
        self.record_files[path] = None
        try:
            if data is None or len(data) > MAX_SIZE:
                raise ValueError("Kayıt normal bir dosya ve en fazla 1 MB olmalı.")
            record = tomllib.loads(data.decode("utf-8"))
            self.record_files[path] = record
            validate_record(path, record)
            self.records[record["id"]] = record
        except (ValueError, RecursionError) as error:
            self.format_issues.append(
                Issue(
                    path,
                    getattr(error, "lineno", 1),
                    f"Geçersiz kayıt: {error}",
                    "Kayıt biçimini düzelt.",
                    ("format", str(error)),
                )
            )

    def read(self, path, data):
        if is_record(path):
            self.read_record(path, data)
        elif supported(path):
            source = scan(path, data)
            self.markers.extend(source.markers)
            self.suppressions.extend(source.suppressions)
            self.scopes_by_file[path] = source.scopes
            if source.warning:
                self.warnings.append(Diagnostic(source.warning, path, 1))

    def integrity_issues(self):
        yield from self.format_issues
        seen = set()
        for marker in self.markers:
            identifier = marker.identifier
            seen.add(identifier)
            record = self.records.get(identifier)
            if record is None:
                yield Issue(
                    marker.path,
                    marker.line,
                    f"Kayıtsız işaret ({identifier}).",
                    "İşaretin kimliğini düzelt veya `ekle` ile kayıt aç.",
                    ("unknown", identifier),
                )
            elif "kapandi" in record:
                yield Issue(
                    marker.path,
                    marker.line,
                    f"Kapanmış kaydın işareti ({identifier}).",
                    "İşareti ve susturmayı kaldır veya kalıcı gerekçe yaz.",
                    ("closed", identifier),
                )
        for identifier, record in sorted(self.records.items()):
            if "kapandi" not in record and identifier not in seen:
                yield Issue(
                    record_path(identifier),
                    1,
                    f"Açık kaydın kodda işareti yok ({identifier}).",
                    "İşareti ekle veya `kapat` kullan.",
                    ("missing", identifier),
                )


def working_settings(repo):
    try:
        (repo.root / SETTINGS_FILE).lstat()
    except FileNotFoundError:
        return Settings()
    return parse_settings(repo.read(SETTINGS_FILE))


def working_snapshot(repo):
    snapshot = Snapshot(settings=working_settings(repo))
    paths = set(repo.files())
    directory = repo.root / ".simdilik"
    if not directory.is_symlink():
        paths.update(f".simdilik/{path.name}" for path in directory.glob("*.toml"))
    for path in sorted(paths):
        if not snapshot.scans(path):
            continue
        data = repo.read(path)
        if data is not None or (is_record(path) and (repo.root / path).is_symlink()):
            snapshot.read(path, data)
    return snapshot


def base_snapshot(repo, base, settings=None, *, settings_warnings=None):
    snapshot = Snapshot(settings=settings if settings is not None else Settings())
    entries = {
        path: (oid, size)
        for path, (oid, size) in sorted(repo.tree(base).items())
        if path == SETTINGS_FILE or snapshot.scans(path)
    }
    blobs = repo.blobs(
        dict.fromkeys(oid for oid, size in entries.values() if size <= MAX_SIZE)
    )
    for path, (oid, size) in entries.items():
        data = bytes(blobs[oid]) if size <= MAX_SIZE else None
        if path == SETTINGS_FILE:
            try:
                snapshot.stored_settings = parse_settings(data)
            except UsageError as error:
                warning = Diagnostic(f"Tabandaki {error}")
                if settings_warnings is None:
                    print(f"Uyarı: {warning.text()}", file=sys.stderr)
                else:
                    settings_warnings.append(warning)
        else:
            snapshot.read(path, data)
    if SETTINGS_FILE not in entries:
        snapshot.stored_settings = Settings()
    return snapshot


def history_issues(current, baseline):
    for path in sorted(baseline.record_files.keys() - current.record_files.keys()):
        yield Issue(
            path,
            1,
            "Kayıt dosyası silinmiş.",
            "Dosyayı geri getir ve `kapat` kullan.",
            (),
        )
    for identifier, old in baseline.records.items():
        path = record_path(identifier)
        new = current.record_files.get(path)
        if new is None:
            continue
        old_extensions = old.get("uzatma", [])
        new_extensions = new.get("uzatma", [])
        if (
            any(old[key] != new.get(key) for key in ("id", "acildi", "bitis"))
            or not isinstance(new_extensions, list)
            or new_extensions[: len(old_extensions)] != old_extensions
        ):
            yield Issue(
                path,
                1,
                "Kayıt tarihi veya uzatma geçmişi değişmiş.",
                "Tarihi elle değiştirme, `uzat` kullan.",
                (),
            )
        if "kapandi" in old and "kapandi" not in new:
            yield Issue(
                path,
                1,
                "Kapanmış kayıt yeniden açılmış.",
                "`ekle` ile yeni kayıt aç.",
                (),
            )


def suppression_issues(current, baseline, renames):
    old_by_text = defaultdict(lambda: defaultdict(Counter))
    for item in baseline.suppressions:
        if (
            item.unowned or item.identifiers
        ) and not baseline.settings.types.isdisjoint(item.types):
            path = renames.get(item.path, item.path)
            old_by_text[path, item.text][item.scope][item.identifiers] += 1
    old_fallback = {
        renames.get(path, path)
        for path, scopes in baseline.scopes_by_file.items()
        if scopes is None
    }

    def take(item, identifiers, exact):
        # None requests any marked suppression. An empty tuple requests an unowned one.
        by_scope = old_by_text.get((item.path, item.text), {})
        current_scopes = current.scopes_by_file[item.path]
        if exact:
            scopes = (item.scope,)
        elif current_scopes is None or item.path in old_fallback:
            scopes = tuple(by_scope)
        else:
            scopes = tuple(scope for scope in by_scope if scope not in current_scopes)
        for scope in scopes:
            counts = by_scope.get(scope)
            if not counts:
                continue
            matched = (
                identifiers
                if identifiers is not None
                else next((key for key in counts if key), None)
            )
            if matched not in counts:
                continue
            counts[matched] -= 1
            if not counts[matched]:
                del counts[matched]
            if not counts:
                del by_scope[scope]
            return matched
        return None

    marked = [item for item in current.suppressions if item.identifiers]
    unowned = current.unowned()
    for exact in (True, False):
        # Reserve retained IDs and diagnose exact matches before using weaker matches.
        marked = [
            item for item in marked if take(item, item.identifiers, exact) is None
        ]
        remaining = []
        for item in unowned:
            if take(item, (), exact) is not None:
                continue
            removed = take(item, None, exact)
            if removed is None:
                remaining.append(item)
            else:
                identifiers = ", ".join(removed)
                yield suppression_issue(
                    item, f"Susturmanın işareti kaldırılmış ({identifiers})."
                )
        unowned = remaining
    for item in unowned:
        yield suppression_issue(item, "Yeni sahipsiz susturma.")


def suppression_issue(item, description):
    return Issue(
        item.path,
        item.line,
        description,
        "Susturmayı kaldır, şimdilik işareti ekle veya kalıcı gerekçe yaz.",
        (),
    )


def audit(repo, current, ref, today, output_format):
    warnings = list(current.warnings)
    old_warnings = []
    information = []
    if output_format == "metin":
        for warning in warnings:
            print(f"Uyarı: {warning.text()}", file=sys.stderr)
    baseline = None
    old_issues = Counter()
    if ref is not None:
        base = repo.merge_base(ref)
        baseline_warnings = []
        baseline = base_snapshot(
            repo, base, current.settings, settings_warnings=baseline_warnings
        )
        warnings.extend(baseline_warnings)
        if output_format == "metin":
            for warning in baseline_warnings:
                print(f"Uyarı: {warning.text()}", file=sys.stderr)
        previous = baseline.stored_settings
        if previous is not None:
            for pattern in current.settings.excluded:
                if pattern not in previous.excluded:
                    information.append(
                        Diagnostic(
                            f"{SETTINGS_FILE} taramayı daraltıyor, yeni haric değeri: {pattern}"
                        )
                    )
            for kind in TYPES:
                if kind in previous.types - current.settings.types:
                    information.append(
                        Diagnostic(
                            f"{SETTINGS_FILE} taramayı daraltıyor, çıkarılan tür: {kind}"
                        )
                    )
        renames = repo.renames(base)
        old_issues.update(
            (renames.get(issue.path, issue.path), issue.identity)
            for issue in baseline.integrity_issues()
        )

    violations = []
    for issue in current.integrity_issues():
        key = (issue.path, issue.identity)
        if old_issues[key]:
            old_issues[key] -= 1
            old_warnings.append(issue.diagnostic())
        else:
            violations.append(issue)
    if baseline is not None:
        violations.extend(history_issues(current, baseline))
        violations.extend(suppression_issues(current, baseline, renames))

    errors = [
        issue.diagnostic()
        for issue in sorted(violations, key=lambda item: (item.path, item.line))
    ]
    unowned = len(current.unowned())
    expired = sum(
        "kapandi" not in record and deadline(record) < today
        for record in current.records.values()
    )
    if output_format == "metin":
        for info in information:
            print(f"Bilgi: {info.text()}")
        for warning in old_warnings:
            print(f"Uyarı: {warning.text()}")
        for error in errors:
            print(error.text())
        print(f"Sahipsiz susturma: {unowned}")
        if expired:
            print(f"Süresi dolmuş açık kayıt: {expired}")
    elif output_format == "github":
        for error in errors:
            error.annotate("error")
        for warning in [*warnings, *old_warnings]:
            warning.annotate("warning")
        for info in [*information, Diagnostic(f"Sahipsiz susturma: {unowned}")]:
            info.annotate("notice")
        if expired:
            Diagnostic(f"Süresi dolmuş açık kayıt: {expired}").annotate("notice")
    else:
        print(
            json.dumps(
                {
                    "surum_bicimi": 1,
                    "ihlaller": [item.row() for item in errors],
                    "uyarilar": [item.row() for item in [*warnings, *old_warnings]],
                    "bilgiler": [item.row() for item in information],
                    "sahipsiz": unowned,
                    "suresi_dolan": expired,
                }
            )
        )
    return int(bool(violations))
