"""Pinned public audio and bilingual references. Nothing is fetched during a session."""

from __future__ import annotations

import csv
import hashlib
import shutil
import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
BASE_URL = f"https://huggingface.co/datasets/google/fleurs/resolve/{REVISION}/data"
DEFAULT_CACHE = Path("eval/cache/fleurs")
REFERENCES = {
    "en_us": "74c046239374deeb60fa63f258f907388093a32bcaa3140965f70ef05c79f7ca",
    "vi_vn": "eb744c2be5f677b49c35527d428a4f647294bd0f67abd790c296e91efaaffb93",
}
ARCHIVE_SHA256 = "d9c2e37b41aacd41bc283554a0a82b5476b36887049774ecb2819dcaaa55a356"
AUDIO_CHECKSUMS = {
    "1980": "3e76cc5728bfd7c24f1039b5c9a47e8d79c7f225605862e977833a4f79249bff",
    "1728": "b174be7730f0aab6a26762130b66f2125392b50550645727bd057d8479fb6219",
    "1967": "deb027c20353dc6c2f0b8bd096e1258f83cc1856f596cfae024983a10713bb8a",
    "1803": "97ab95f72ba72feb97a842a3fc5677cf0bc94e36e7bdfba1481addb43439c8ee",
    "1802": "80c74220cd80f918367c517e5ddff1ea9b2d366b7711b83a276a828564cfcc49",
    "1818": "b101b7f29adf9cc797ef70b1c058a72696decf6a1c685ebdd57e05660bc80e33",
    "1847": "47cffa89c2365c7df9cbf6ca59f2d4eceee466cb625a21fe9e4a665e36342baf",
    "1931": "e892c7056577fa03968694e5dce6b4c38072c91d48342bb6468b4250eb5bd313",
    "1755": "d35adbca78a200a42ccbbfcfcb02dbe1a7af301bceda994a67bffd1d90904dc3",
    "1885": "3e9a996c5e8ed9c70a6e48c38aa44e9f9c8033b3669c74f662944e24830f842d",
    "1992": "f3ad459ca15c02e37e20683a20e6d44b92c3f9a3d81cc6ece5ef30e4ebbbf13d",
    "1973": "3b8b975d3d4725124d82561e0214a3c8cfe00ec517754110725ce71856b56efe",
}


class DatasetError(Exception):
    """The requested evaluation data cannot be read or verified."""


@dataclass(frozen=True)
class Sample:
    audio: Path
    english: str
    vietnamese: str


def _verify(path: Path, checksum: str) -> None:
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != checksum:
        raise DatasetError(f"checksum mismatch: {path.name}")


def _download(url: str, path: Path, checksum: str) -> None:
    if path.is_file():
        _verify(path, checksum)
        return
    with TemporaryDirectory(dir=path.parent) as temp:
        pending = Path(temp) / path.name
        try:
            with urlopen(url, timeout=60) as source, pending.open("wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
        except OSError as exc:
            raise DatasetError(f"cannot download {path.name}: {exc}") from exc
        _verify(pending, checksum)
        pending.replace(path)


def _read_refs(path: Path) -> dict[str, tuple[str, str]]:
    by_id = {}
    with path.open(encoding="utf-8", newline="") as file:
        for id_, name, reference, *_ in csv.reader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            by_id.setdefault(id_, (name, reference))
    return by_id


def _samples(cache: Path, checksums: Mapping[str, str]) -> list[Sample]:
    en = _read_refs(cache / "en_us.tsv")
    vi = _read_refs(cache / "vi_vn.tsv")
    return [Sample(cache / en[id_][0], en[id_][1], vi[id_][1]) for id_ in checksums]


def load_samples(cache: Path) -> list[Sample]:
    """Read the cache without making a network request."""
    try:
        for locale, checksum in REFERENCES.items():
            _verify(cache / f"{locale}.tsv", checksum)
        samples = _samples(cache, AUDIO_CHECKSUMS)
        for sample, checksum in zip(samples, AUDIO_CHECKSUMS.values(), strict=True):
            _verify(sample.audio, checksum)
    except FileNotFoundError as exc:
        raise DatasetError(f"missing public evaluation data in {cache}; run li eval fetch") from exc
    return samples


def fetch(
    cache: Path,
    base_url: str = BASE_URL,
    references: Mapping[str, str] = REFERENCES,
    archive_checksum: str = ARCHIVE_SHA256,
    audio_checksums: Mapping[str, str] = AUDIO_CHECKSUMS,
) -> list[Sample]:
    cache.mkdir(parents=True, exist_ok=True)
    for locale, checksum in references.items():
        _download(f"{base_url}/{locale}/test.tsv", cache / f"{locale}.tsv", checksum)
    samples = _samples(cache, audio_checksums)
    missing = {}
    for sample, checksum in zip(samples, audio_checksums.values(), strict=True):
        if sample.audio.is_file():
            _verify(sample.audio, checksum)
        else:
            missing[f"test/{sample.audio.name}"] = (sample.audio, checksum)
    if not missing:
        return samples
    with TemporaryDirectory(dir=cache) as temp:
        scratch = Path(temp)
        archive = scratch / "test.tar.gz"
        _download(f"{base_url}/en_us/audio/test.tar.gz", archive, archive_checksum)
        with tarfile.open(archive, "r|gz") as tar:
            for member in tar:
                if member.name not in missing or not member.isfile():
                    continue
                path, checksum = missing.pop(member.name)
                pending = scratch / path.name
                source = tar.extractfile(member)
                assert source is not None
                with source, pending.open("wb") as target:
                    shutil.copyfileobj(source, target)
                _verify(pending, checksum)
                pending.replace(path)
                if not missing:
                    break
        if missing:
            raise DatasetError(f"missing from {archive.name}: {', '.join(missing)}")
    return samples
