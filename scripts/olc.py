"""5.000 kaynak dosyalık geçici Git deposunda denetim süresini ölç."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

COUNT = 5_000


def measure(source, repo):
    env = {
        **{
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        },
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "PYTHONPATH": str(source),
    }
    limit = perf_counter() + 55

    def run(*args):
        return subprocess.run(
            args,
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=max(0, limit - perf_counter()),
        )

    run("git", "init", "-q")
    for index in range(COUNT):
        if perf_counter() >= limit:
            raise TimeoutError("Ölçüm süresi doldu.")
        path = repo / f"modul_{index:04d}.py"
        path.write_text(
            "import pytest\n\n@pytest.mark.skip\n"
            f"def test_ornek_{index}():\n    assert {index} >= 0\n\n"
            "def hesapla(deger):\n    return sum(i * deger for i in range(10))\n",
            encoding="utf-8",
        )
    run("git", "add", ".")
    run(
        "git",
        "-c",
        "user.name=Ölçüm",
        "-c",
        "user.email=olcum@example.invalid",
        "commit",
        "-qm",
        "Taban",
    )
    path = repo / "modul_0000.py"
    path.write_text(
        path.read_text(encoding="utf-8") + "\nsonuc = hesapla(2)\n", encoding="utf-8"
    )

    start = perf_counter()
    result = run(sys.executable, "-m", "simdilik", "denetle", "--taban", "HEAD")
    elapsed = perf_counter() - start
    if result.stdout != f"Sahipsiz susturma: {COUNT}\n" or result.stderr:
        raise RuntimeError(
            f"Beklenmeyen denetim sonucu: {result.stdout}{result.stderr}"
        )
    print(f"{COUNT} kaynak dosyası, denetim: {elapsed:.3f} sn")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--kaynak",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "src",
        help="Ölçülecek sürümün src dizini.",
    )
    args = parser.parse_args()
    with TemporaryDirectory(prefix="simdilik-olcum-") as directory:
        measure(args.kaynak.resolve(), Path(directory))


if __name__ == "__main__":
    main()
