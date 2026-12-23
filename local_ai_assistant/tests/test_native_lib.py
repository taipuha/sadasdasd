"""Native engine download: extraction safety, ordering, digest verification."""

import hashlib
import io
import tarfile
import threading

import pytest

from model_catalog import DownloadError
from native_lib import (
    NATIVE_ASSET_SHA256,
    delete_native_lib,
    download_native_lib,
    extract_native_libs,
    find_native_libs,
    has_engine,
    supports_download,
)


def make_tarball(members: dict) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, data: bytes):
        self._data = data
        self.headers = {"Content-Length": str(len(data))}
        self._pos = 0

    def read(self, n=-1):
        chunk = self._data[self._pos:self._pos + (n if n > 0 else len(self._data))]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_supports_download_only_arm64():
    assert supports_download("arm64-v8a")
    assert not supports_download("armeabi-v7a")
    assert not supports_download(None)


def test_extract_only_so_and_order(tmp_path):
    tarball = tmp_path / "engine.tar.gz"
    tarball.write_bytes(make_tarball({
        "llama": b"binary",
        "libllama.so": b"llama",
        "libggml.so": b"ggml",
        "libggml-cpu.so": b"cpu",
        "libggml-base.so": b"base",
        "README.md": b"docs",
    }))
    extracted = extract_native_libs(tarball, tmp_path / "native")
    assert [p.name for p in extracted] == [
        "libggml-base.so", "libggml.so", "libggml-cpu.so", "libllama.so"]
    assert has_engine(tmp_path / "native")
    assert not (tmp_path / "native" / "llama").exists()


def test_extract_rejects_path_traversal(tmp_path):
    tarball = tmp_path / "evil.tar.gz"
    tarball.write_bytes(make_tarball({
        "../escape.so": b"evil",
        "/abs/path.so": b"evil",
        "nested/../libggml.so": b"evil",
        "nested/libllama.so": b"ok",
    }))
    extracted = extract_native_libs(tarball, tmp_path / "native")
    assert [p.name for p in extracted] == ["libllama.so"]
    assert not (tmp_path / "escape.so").exists()


def test_find_native_libs_missing_dir(tmp_path):
    assert find_native_libs(tmp_path / "nope") == []
    assert not has_engine(tmp_path / "nope")


def test_download_native_lib_verifies_digest(tmp_path, monkeypatch):
    payload = make_tarball({"libllama.so": b"llama", "libggml.so": b"ggml"})
    monkeypatch.setattr("native_lib.NATIVE_ASSET_SHA256",
                        hashlib.sha256(payload).hexdigest())
    libs = download_native_lib(
        tmp_path / "native",
        opener=lambda req, timeout: FakeResponse(payload),
    )
    assert [p.name for p in libs] == ["libggml.so", "libllama.so"]
    assert has_engine(tmp_path / "native")
    # The tarball itself is removed after extraction.
    assert not list((tmp_path / "native").glob("*.tar.gz"))


def test_download_native_lib_bad_digest(tmp_path, monkeypatch):
    payload = make_tarball({"libllama.so": b"llama"})
    monkeypatch.setattr("native_lib.NATIVE_ASSET_SHA256", "0" * 64)
    with pytest.raises(DownloadError):
        download_native_lib(tmp_path / "native",
                            opener=lambda req, timeout: FakeResponse(payload))
    assert not has_engine(tmp_path / "native")


def test_delete_native_lib(tmp_path):
    (tmp_path / "libllama.so").write_bytes(b"x")
    (tmp_path / "libggml.so").write_bytes(b"x")
    (tmp_path / "keep.txt").write_text("keep")
    assert delete_native_lib(tmp_path) == 2
    assert (tmp_path / "keep.txt").exists()
