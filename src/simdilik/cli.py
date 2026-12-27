import argparse
import json
import re
import shlex
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime

from . import __version__
from .audit import Diagnostic, audit, working_settings, working_snapshot
from .placement import add_at_location
from .records import deadline, new_id, parse_deadline, require_text, write_record
from .repository import Repository, UsageError, repository_root
from .settings import TYPES


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        translations = {
            "the following arguments are required: ": "zorunlu argümanlar: ",
            "unrecognized arguments: ": "tanınmayan argümanlar: ",
            "expected one argument": "bir değer bekleniyor",
            "invalid choice: ": "geçersiz seçim: ",
            "choose from ": "seçenekler: ",
        }
        for original, translated in translations.items():
            message = message.replace(original, translated)
        self.exit(2, f"Hata: {message}\n")

    def format_usage(self):
        return super().format_usage().replace("usage:", "Kullanım:", 1)

    def format_help(self):
        return (
            super()
            .format_help()
            .replace("usage:", "Kullanım:", 1)
            .replace("positional arguments:", "Konumsal argümanlar:")
            .replace("options:", "Seçenekler:")
            .replace("show this help message and exit", "yardımı göster ve çık")
        )


def parser(audit_format):
    cli = Parser(prog="simdilik", description="Geçici kod susturmalarını takip et.")
    cli.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="sürümü göster ve çık",
    )
    commands = cli.add_subparsers(dest="command", required=True, metavar="KOMUT")
    add = commands.add_parser("ekle", help="Kayıt aç.")
    add.add_argument("--ne", required=True)
    add.add_argument("--neden", required=True)
    add.add_argument("--bitis", required=True)
    add.add_argument("--sahip")
    add.add_argument("--bedel")
    add.add_argument("--yer", metavar="DOSYA:SATIR")
    extend = commands.add_parser("uzat", help="Kayıt süresini uzat.")
    extend.add_argument("id", metavar="ID")
    extend.add_argument("--bitis", required=True)
    extend.add_argument("--neden", required=True)
    extend.add_argument("--kim")
    close = commands.add_parser("kapat", help="Kaydı kapat.")
    close.add_argument("id", metavar="ID")
    close.add_argument("--sonuc", default="")
    close.add_argument("--kim")
    check = commands.add_parser("denetle", help="Kayıtları ve değişiklikleri denetle.")
    check.add_argument("--taban", metavar="REF")
    check.add_argument(
        "--bicim", choices=("metin", "github", "json"), default=audit_format
    )
    daily = commands.add_parser("gunluk", help="Bitiş tarihlerini kontrol et.")
    daily.add_argument("--yaklasan", default="7", metavar="GÜN")
    for name, help_text in (
        ("liste", "Açık kayıtları listele."),
        ("sahipsiz", "Sahipsiz susturmaları listele."),
        ("rapor", "Kayıt sayılarını ve kapanma süresini göster."),
    ):
        commands.add_parser(name, help=help_text).add_argument(
            "--json", action="store_true"
        )
    commands.choices["sahipsiz"].add_argument("--tur", action="append", choices=TYPES)
    return cli


def actor(repo, explicit, flag):
    if explicit is not None:
        require_text(explicit, flag)
        return explicit.strip()
    result = repo.git("config", "--get", "user.name", check=False)
    name = result.stdout.decode("utf-8", errors="replace").strip()
    if not name:
        raise UsageError(f"Git user.name tanımlı değil. {flag} ile adını yaz.")
    return name


def add_record(repo, args, today, settings):
    require_text(args.ne, "ne")
    require_text(args.neden, "neden")
    end = parse_deadline(args.bitis, today)
    if end < today:
        raise UsageError("Bitiş tarihi geçmişte olamaz.")
    owner = actor(repo, args.sahip, "--sahip")
    record = {
        "id": new_id(repo.root),
        "ne": args.ne,
        "neden": args.neden,
        "sahip": owner,
        "acildi": today,
        "bitis": end,
    }
    if args.bedel is not None:
        record["bedel"] = args.bedel
    if args.yer is None:
        write_record(repo.root, record, create=True)
    else:
        add_at_location(repo, settings, args.yer, record)
    print(f"şimdilik({record['id']}): {' '.join(args.ne.split())}")


def update_record(repo, snapshot, args, today):
    record = snapshot.records.get(args.id)
    if record is None:
        raise UsageError(f"Geçerli kayıt bulunamadı: {args.id}")
    if "kapandi" in record:
        raise UsageError(f"Kayıt zaten kapalı: {args.id}")
    if args.command == "uzat":
        end = parse_deadline(args.bitis, today)
        if end <= max(today, deadline(record)):
            raise UsageError("Yeni bitiş, geçerli bitişten ve bugünden sonra olmalı.")
        require_text(args.neden, "neden")
        record.setdefault("uzatma", []).append(
            {
                "tarih": today,
                "yeni_bitis": end,
                "kim": actor(repo, args.kim, "--kim"),
                "neden": args.neden,
            }
        )
        message = f"{args.id} uzatıldı. Yeni bitiş {end}."
        if len(record["uzatma"]) >= 3:
            message += f" Toplam {len(record['uzatma'])} uzatma."
    else:
        locations = [
            f"{item.path}:{item.line}"
            for item in snapshot.markers
            if item.identifier == args.id
        ]
        if locations:
            raise UsageError(f"{args.id} işareti hâlâ kodda: {', '.join(locations)}")
        record.update(
            kapandi=today, kapatan=actor(repo, args.kim, "--kim"), sonuc=args.sonuc
        )
        message = f"{args.id} kapatıldı."
    write_record(repo.root, record)
    print(message)


def open_records(snapshot):
    return sorted(
        (record for record in snapshot.records.values() if "kapandi" not in record),
        key=lambda record: (deadline(record), record["id"]),
    )


def print_json(value):
    print(json.dumps(value, ensure_ascii=True, default=date.isoformat))


def list_records(snapshot, today, as_json):
    locations = defaultdict(list)
    for marker in snapshot.markers:
        locations[marker.identifier].append(
            {"dosya": marker.path, "satir": marker.line}
        )
    rows = [
        {
            "id": record["id"],
            "ne": record["ne"],
            "neden": record["neden"],
            "sahip": record["sahip"],
            "bitis": deadline(record),
            "geciken_gun": max(0, (today - deadline(record)).days),
            "uzatma_sayisi": len(record.get("uzatma", [])),
            "yerler": locations[record["id"]],
            **({"bedel": record["bedel"]} if "bedel" in record else {}),
        }
        for record in open_records(snapshot)
    ]
    if as_json:
        print_json(rows)
    else:
        for row in rows:
            places = ", ".join(
                f"{item['dosya']}:{item['satir']}" for item in row["yerler"]
            )
            left = (row["bitis"] - today).days
            when = f"{-left} gün gecikti" if left < 0 else f"{left} gün kaldı"
            print(
                f"{row['id']}  {row['bitis']}  {row['ne']}  ({row['sahip']})  "
                f"{when}  {row['uzatma_sayisi']} uzatma  "
                f"{places or 'işaret yok'}"
            )
    return 0


def one_line(text):
    text = re.sub(r"[\u061c\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text)
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).split())


def daily(snapshot, today, upcoming):
    if not re.fullmatch(r"[0-9]+", upcoming):
        raise UsageError("--yaklasan için sıfır veya pozitif tam sayı yaz.")
    days = int(upcoming)
    expired = bool(snapshot.format_issues)
    for record in open_records(snapshot):
        remaining = (deadline(record) - today).days
        title = one_line(record["ne"])
        if remaining < 0:
            expired = True
            print(
                f"Geciken  {record['id']}  {deadline(record)}  {-remaining} gün  {title}"
            )
        elif remaining <= days:
            print(
                f"Yaklaşan  {record['id']}  {deadline(record)}  {remaining} gün  {title}"
            )
    return int(expired)


def blame_ages(repo, path, today):
    result = repo.git("blame", "--line-porcelain", "--", path, check=False)
    ages = {}
    if result.returncode:
        return ages
    for line in result.stdout.split(b"\n"):
        header = re.fullmatch(rb"([0-9a-f]{40,64}) \d+ (\d+)(?: \d+)?", line)
        if header:
            final_line = int(header[2])
            committed = bool(header[1].strip(b"0"))
        elif line.startswith(b"author-time ") and committed:
            changed = datetime.fromtimestamp(int(line.split()[1]), UTC).date()
            ages[final_line] = max(0, (today - changed).days)
    return ages


def unowned(repo, snapshot, today, as_json, types):
    by_file = {}
    rows = []
    selected = set(types) if types else None
    if selected and (excluded := selected - snapshot.settings.types):
        print(
            f"Uyarı: --tur {', '.join(sorted(excluded))} simdilik.toml içindeki turler listesinde yok.",
            file=sys.stderr,
        )
    for item in snapshot.unowned(selected):
        if item.path not in by_file:
            by_file[item.path] = blame_ages(repo, item.path, today)
        rows.append(
            {
                "dosya": item.path,
                "satir": item.line,
                "metin": item.display,
                "yas_gun": by_file[item.path].get(item.line),
                "turler": list(item.types),
            }
        )
    rows.sort(
        key=lambda row: (
            row["yas_gun"] is None,
            -(row["yas_gun"] or 0),
            row["dosya"],
            row["satir"],
        )
    )
    if as_json:
        print_json(rows)
    else:
        for row in rows:
            age = row["yas_gun"]
            detail = (
                "satırın yaşı bilinmiyor"
                if age is None
                else f"satır en son {age} gün önce değişti"
            )
            kinds = ", ".join(row["turler"])
            print(f"{row['dosya']}:{row['satir']}  [{kinds}]  {detail}  {row['metin']}")
        counts = Counter(kind for row in rows for kind in row["turler"])
        print("Türlere göre: " + ", ".join(f"{kind}: {counts[kind]}" for kind in TYPES))
    return 0


def report(snapshot, today, as_json):
    records = list(snapshot.records.values())
    opened = open_records(snapshot)
    closed = [record for record in records if "kapandi" in record]
    durations = [(record["kapandi"] - record["acildi"]).days for record in closed]
    values = {
        "acik": len(opened),
        "geciken": sum(deadline(record) < today for record in opened),
        "kapanan": len(closed),
        "kapanma_suresi_ortanca_gun": statistics.median(durations)
        if durations
        else None,
        "uzatilan": sum(bool(record.get("uzatma")) for record in records),
        "uc_ve_uzeri_uzatilan": sum(
            len(record.get("uzatma", [])) >= 3 for record in records
        ),
    }
    if as_json:
        print_json(values)
    else:
        for key, label in zip(
            values,
            (
                "Açık",
                "Geciken",
                "Kapanan",
                "Ortanca kapanma süresi (gün)",
                "Uzatılan",
                "Üç veya daha çok uzatılan",
            ),
            strict=True,
        ):
            value = values[key] if values[key] is not None else "—"
            print(f"{label}: {value}")
    return 0


def action_main(command):
    try:
        argv = shlex.split(command)
    except ValueError:
        print("Hata: Komutun tırnaklarını kontrol et.", file=sys.stderr)
        return 2
    return main(argv, audit_format="github")


def main(argv=None, *, audit_format="metin"):
    args = parser(audit_format).parse_args(argv)
    today = datetime.now(UTC).date()
    try:
        repo = Repository(repository_root())
        if args.command == "ekle":
            add_record(repo, args, today, working_settings(repo))
            return 0
        snapshot = working_snapshot(repo)
        if args.command == "denetle":
            return audit(repo, snapshot, args.taban, today, args.bicim)

        def warn(message):
            if args.command == "gunluk":
                message = one_line(message)
            print(f"Uyarı: {message}", file=sys.stderr)

        for warning in snapshot.warnings:
            warn(warning.text())
        for issue in snapshot.format_issues:
            warn(f"{issue.path}:{issue.line}  {issue.description}")
        if args.command in {"uzat", "kapat"}:
            update_record(repo, snapshot, args, today)
            return 0
        if args.command == "gunluk":
            return daily(snapshot, today, args.yaklasan)
        if args.command == "liste":
            return list_records(snapshot, today, args.json)
        if args.command == "sahipsiz":
            return unowned(repo, snapshot, today, args.json, args.tur)
        return report(snapshot, today, args.json)
    except (UsageError, ValueError, OSError) as error:
        if args.command == "denetle" and args.bicim == "github":
            Diagnostic(f"Hata: {error}").annotate("error")
        else:
            message = one_line(str(error)) if args.command == "gunluk" else str(error)
            print(f"Hata: {message}", file=sys.stderr)
        return 2
