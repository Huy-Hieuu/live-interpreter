import hashlib
import io
import tarfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from live_interpreter.eval.datasets import DatasetError, fetch


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def dataset_server():
    audio = b"synthetic sample"
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        clip = tarfile.TarInfo("test/example.wav")
        clip.size = len(audio)
        tar.addfile(clip, io.BytesIO(audio))
    files = {
        "/en_us/test.tsv": b"1\texample.wav\tHello!\n",
        "/vi_vn/test.tsv": "1\tother.wav\tXin chào!\n".encode(),
        "/en_us/audio/test.tar.gz": archive.getvalue(),
    }
    requests: Counter[str] = Counter()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests[self.path] += 1
            self.send_response(200)
            self.end_headers()
            self.wfile.write(files[self.path])

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield (
                f"http://127.0.0.1:{server.server_port}",
                {locale: _sha(files[f"/{locale}/test.tsv"]) for locale in ("en_us", "vi_vn")},
                _sha(archive.getvalue()),
                {"1": _sha(audio)},
                requests,
            )
        finally:
            server.shutdown()
            thread.join()


def test_fetch_reuses_files_and_matches_references(tmp_path: Path, dataset_server) -> None:
    url, references, archive, clips, requests = dataset_server
    (sample,) = fetch(tmp_path, url, references, archive, clips)
    assert sample.english == "Hello!"
    assert sample.vietnamese == "Xin chào!"
    assert sample.audio.read_bytes() == b"synthetic sample"
    assert fetch(tmp_path, url, references, archive, clips) == [sample]
    assert requests == {"/en_us/test.tsv": 1, "/vi_vn/test.tsv": 1, "/en_us/audio/test.tar.gz": 1}


def test_fetch_rejects_corrupt_download_before_publishing(tmp_path: Path, dataset_server) -> None:
    url, references, archive, _, _ = dataset_server
    with pytest.raises(DatasetError, match=r"checksum mismatch: example\.wav"):
        fetch(tmp_path, url, references, archive, {"1": "0" * 64})
    assert not (tmp_path / "example.wav").exists()
