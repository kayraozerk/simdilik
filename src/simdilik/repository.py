import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

RECORD_DIR = ".simdilik"
SETTINGS_FILE = "simdilik.toml"
MAX_SIZE = 1_000_000


class UsageError(Exception):
    pass


def git(*args, cwd=None, env=None, check=True, input=None):
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=env,
            input=input,
            capture_output=True,
        )
    except FileNotFoundError as error:
        raise UsageError(
            "Git bulunamadı. Git’i kur ve PATH üzerinden erişilebildiğini doğrula."
        ) from error
    if check and result.returncode:
        detail = os.fsdecode(result.stderr).strip()
        raise UsageError(f"Git komutu başarısız ({args[0]}): {detail}")
    return result


def repository_root():
    result = git("rev-parse", "--show-toplevel", check=False)
    if result.returncode:
        raise UsageError("Bu komutu bir Git deposunun içinde çalıştır.")
    root = Path(os.fsdecode(result.stdout.rstrip(b"\n")))
    if git("rev-parse", "--verify", "HEAD", cwd=root, check=False).returncode:
        raise UsageError("Depoda henüz ilk commit yok. Önce bir commit oluştur.")
    return root


def paths(data):
    return [os.fsdecode(path) for path in data.split(b"\0") if path]


def is_record(path):
    return (
        path.startswith(RECORD_DIR + "/")
        and path.count("/") == 1
        and path.endswith(".toml")
    )


class Repository:
    def __init__(self, root):
        self.root = root

    def git(self, *args, **kwargs):
        return git(*args, cwd=self.root, **kwargs)

    def files(self):
        result = self.git(
            "ls-files", "-z", "--cached", "--others", "--exclude-standard"
        )
        return sorted(set(paths(result.stdout)))

    def read(self, path):
        file = self.root / path
        if file.is_symlink() or not file.is_file():
            return None
        with file.open("rb") as stream:
            return stream.read(MAX_SIZE + 1)

    def merge_base(self, ref):
        result = self.git("merge-base", "--", ref, "HEAD", check=False)
        if result.returncode:
            message = f"Taban bulunamadı veya HEAD ile ortak geçmiş yok: {ref}"
            if (
                self.git("rev-parse", "--is-shallow-repository").stdout.strip()
                == b"true"
            ):
                message += ". Sığ klon için checkout adımında fetch-depth: 0 kullan."
            raise UsageError(message)
        return result.stdout.decode("ascii").strip()

    def tree(self, commit):
        result = self.git("ls-tree", "-r", "-z", "-l", commit)
        blobs = {}
        for entry in result.stdout.split(b"\0"):
            if not entry:
                continue
            metadata, path = entry.split(b"\t", 1)
            mode, kind, oid, size = metadata.split()
            if path == SETTINGS_FILE.encode() and mode in {b"120000", b"160000"}:
                blobs[SETTINGS_FILE] = (oid.decode("ascii"), MAX_SIZE + 1)
            elif kind == b"blob" and mode != b"120000":
                blobs[os.fsdecode(path)] = (oid.decode("ascii"), int(size))
        return blobs

    def blobs(self, object_ids):
        if not object_ids:
            return {}
        request = ("\n".join(object_ids) + "\n").encode("ascii")
        result = self.git("cat-file", "--batch", input=request)
        output = memoryview(result.stdout)
        blobs = {}
        offset = 0
        for oid in object_ids:
            end = result.stdout.find(b"\n", offset)
            header = result.stdout[offset:end].split()
            if len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]:
                raise UsageError(f"Taban dosyası Git nesne deposundan okunamadı: {oid}")
            size = int(header[2])
            start = end + 1
            blobs[oid] = output[start : start + size]
            offset = start + size + 1
        return blobs

    def renames(self, base):
        # Git yeniden adlandırmaları, çalışma ağacındaki izlenmeyen hedefler
        # dahil, geçici dizin ve nesne deposu üzerinden değerlendirir.
        with TemporaryDirectory(prefix="simdilik-") as directory:
            objects = Path(directory) / "objects"
            objects.mkdir()
            original = self.git(
                "rev-parse", "--path-format=absolute", "--git-path", "objects"
            )
            alternate = os.fsdecode(original.stdout.rstrip(b"\n"))
            env = {
                **os.environ,
                "GIT_INDEX_FILE": str(Path(directory) / "index"),
                "GIT_OBJECT_DIRECTORY": str(objects),
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": (
                    alternate
                    + os.pathsep
                    + os.environ["GIT_ALTERNATE_OBJECT_DIRECTORIES"]
                    if os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
                    else alternate
                ),
            }
            # Mevcut indeks, zorla eklenmiş yok sayılan dosyaları da korur.
            index = self.git(
                "rev-parse", "--path-format=absolute", "--git-path", "index"
            )
            index_path = Path(os.fsdecode(index.stdout.rstrip(b"\n")))
            if index_path.is_file():
                Path(env["GIT_INDEX_FILE"]).write_bytes(index_path.read_bytes())
            else:
                self.git("read-tree", "HEAD", env=env)
            self.git("add", "-u", env=env)
            untracked = self.git(
                "ls-files", "-z", "--others", "--exclude-standard", env=env
            )
            # Git listelerken iç depoları sondaki eğik çizgiyle gösterir.
            ordinary = [
                path for path in paths(untracked.stdout) if not path.endswith("/")
            ]
            if ordinary:
                self.git(
                    "--literal-pathspecs",
                    "add",
                    "--pathspec-from-file=-",
                    "--pathspec-file-nul",
                    env=env,
                    input=b"".join(os.fsencode(path) + b"\0" for path in ordinary),
                )
            diff = self.git(
                "diff",
                "--cached",
                "-M",
                "--name-status",
                "-z",
                "--diff-filter=R",
                base,
                "--",
                env=env,
            )
        fields = paths(diff.stdout)
        return {
            old: new
            for _, old, new in zip(fields[::3], fields[1::3], fields[2::3], strict=True)
        }
