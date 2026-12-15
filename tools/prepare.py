"""Упаковка неизменяемого выпуска и подготовка только разрешённых файлов образа."""

import argparse
import gzip
import hashlib
import json
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "voices/alisa"
BUILD = ROOT / "build"
DIST = ROOT / "dist"
MANIFEST = (CONFIG / "manifest.json").read_bytes()
MODEL = json.loads(MANIFEST)
VERSION = MODEL["version"]
NAME = f"pulsar-{VERSION}.tar.gz"
RELEASE = f"https://github.com/Morvex885/pulsar-voices/releases/download/{VERSION}/{NAME}"
REV = MODEL["dictionary"]["revision"]
SOURCES = {
    "mitrokun": (
        f"https://codeload.github.com/mitrokun/espeak-ng-data/tar.gz/{REV}",
        "921e00310def000771f57b67b1d2b4d9c0250b848e60b6c25984a60b4530435b",
    ),
    "piper": (
        "https://codeload.github.com/OHF-Voice/piper1-gpl/tar.gz/639388b6317fc4731e91d53da42aea68fd4166ff",
        "a7045b7ef4268d1088047c20a69ae447b552e579dacb42d3dc18f53576aa54ce",
    ),
    "espeak": (
        "https://codeload.github.com/espeak-ng/espeak-ng/tar.gz/724808c5a83f9ef95fdd0db886ba7ba537ff224a",
        "7d8ebd78201923a443245362a928999977d1721c3eeba596eafc6ea8db7e243c",
    ),
    "num2words": (
        "https://files.pythonhosted.org/packages/f6/58/ad645bd38b4b648eb2fc2ba1b909398e54eb0cbb6a7dbd2b4953e38c9621/num2words-0.5.14.tar.gz",
        "b066ec18e56b6616a3b38086b5747daafbaa8868b226a36127e0451c0cf379c6",
    ),
}
FORK = [
    "__init__.py",
    "__main__.py",
    "english_normalizer.py",
    "espeak_fixes.py",
    "handler.py",
    "homographs.py",
    "homographs.txt",
    "russian_normalizer.py",
    "sentence_boundary.py",
    "vse_yoficator.py",
    "yo.dat",
    "yo.txt",
]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    if path.is_symlink() or not path.is_file() or digest(path) != expected:
        raise ValueError(f"Ошибка проверки SHA-256: {path}")


def download(url, expected, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            part = Path(tmp) / "archive"
            with urllib.request.urlopen(url, timeout=90) as response, part.open("xb") as out:
                if not response.url.startswith("https://"):
                    raise ValueError("Требуется HTTPS")
                shutil.copyfileobj(response, out)
            verify(part, expected)
            part.rename(path)
    verify(path, expected)
    return path


def source(name):
    return download(*SOURCES[name], BUILD / "sources" / f"{name}.tar.gz")


def fork_files(dest, names):
    # Не извлекаем посторонние модели и инструменты из репозитория автора.
    todo = {f"espeak-ng-data-{REV}/{name}": dest / local for name, local in names.items()}
    with tarfile.open(source("mitrokun"), "r|gz") as archive:
        for entry in archive:
            if entry.name in todo:
                copy_member(archive, entry, todo.pop(entry.name))
    if todo:
        raise ValueError(f"Не найдены файлы: {list(todo)}")


def copy_member(archive, entry, target):
    if entry.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or entry.issparse():
        raise ValueError(f"Не обычный файл: {entry.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.extractfile(entry) as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)


def unpack(path, expected, dest):
    verify(path, expected)
    dest.mkdir()
    requested = dict(MODEL["files"])
    requested["manifest.json"] = {
        "size": len(MANIFEST),
        "sha256": hashlib.sha256(MANIFEST).hexdigest(),
    }
    with tarfile.open(path, "r|gz") as archive:
        for entry in archive:
            # Список берём из Git, не из недоверенного архива. pop запрещает дубликаты.
            record = requested.pop(entry.name, None)
            if not record or record["size"] != entry.size:
                raise ValueError(f"Неожиданный файл, дубль или размер: {entry.name}")
            target = dest / entry.name
            copy_member(archive, entry, target)
            verify(target, record["sha256"])
    if requested:
        raise ValueError(f"Не хватает файлов: {list(requested)}")


def pack(voice):
    DIST.mkdir(exist_ok=True)
    output = DIST / NAME
    if output.exists() or (DIST / "SHA256SUMS").exists():
        raise FileExistsError("В dist уже есть выпуск. Не перезаписываю.")
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        work = Path(tmp)
        fork_files(
            work,
            {n: f"dictionary-source/{n}" for n in ("ph_russian", "ru_rules")}
            | {n: n for n in MODEL["files"] if n.startswith("espeak-ng-data/")},
        )
        paths = {"manifest.json": CONFIG / "manifest.json", "NOTICE": CONFIG / "NOTICE"}
        for name, record in MODEL["files"].items():
            if name.startswith("voice/"):
                paths[name] = voice / Path(name).name
            elif name == "LICENSE" or name.startswith("licenses/"):
                paths[name] = ROOT / name
            p = paths.setdefault(name, work / name)
            verify(p, record["sha256"])
        bundle = work / NAME
        with (
            bundle.open("xb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz,
            tarfile.open(fileobj=gz, mode="w|", format=tarfile.USTAR_FORMAT) as tar,
        ):
            for name, file in sorted(paths.items()):
                member = tarfile.TarInfo(name)
                member.size = file.stat().st_size
                with file.open("rb") as stream:
                    tar.addfile(member, stream)
        checksum = digest(bundle)
        unpack(bundle, checksum, work / "verify")
        bundle.rename(output)
        with (DIST / "SHA256SUMS").open("x") as f:
            print(checksum, NAME, sep="  ", file=f)
        print(checksum, output, output.stat().st_size)


def expected_hash():
    checksum, name = (CONFIG / "SHA256SUMS").read_text().split()
    if name != NAME:
        raise ValueError("Имя выпуска не соответствует manifest.json")
    return checksum


def fetch(archive):
    BUILD.mkdir(exist_ok=True)
    expected = expected_hash()
    archive = archive or download(RELEASE, expected, BUILD / NAME)
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        stage = Path(tmp) / "files"
        unpack(archive, expected, stage)
        overlay = stage / "overlay"
        fork_files(overlay, {f"wyoming_piper_accent/2.0+/{n}": f"wyoming_piper/{n}" for n in FORK})
        shutil.copyfile(CONFIG / "user.txt", overlay / "wyoming_piper/user.txt")
        (overlay / "wyoming_piper/voices.json").write_text("{}\n")
        (overlay / "piper").mkdir()
        (stage / "espeak-ng-data").rename(overlay / "piper/espeak-ng-data")
        for name in ("piper", "espeak", "num2words"):
            source(name)
        for name in ("voice", "overlay", "dictionary-source"):
            dst = BUILD / name
            if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
                raise ValueError(f"Неверный каталог: {dst}")
            if dst.exists():
                dst.rename(Path(tmp) / name)
            (stage / name).rename(dst)
    print(f"{VERSION}: файлы проверены и подготовлены в {BUILD}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("pack").add_argument("--voice", required=True, type=Path)
    commands.add_parser("fetch").add_argument("--archive", type=Path)
    commands.add_parser("verify").add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.command == "pack":
        pack(args.voice)
    elif args.command == "fetch":
        fetch(args.archive)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            unpack(args.archive, expected_hash(), Path(tmp) / "verified")


if __name__ == "__main__":
    main()
