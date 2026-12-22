"""Device detection, catalog sanity, download verification helpers."""

import hashlib
import io
import os
import threading

import pytest

from model_catalog import (
    CATALOG,
    CATALOG_BY_ID,
    DeviceInfo,
    ModelInfo,
    ModelManager,
    abi_from_machine,
    detect_device,
    download_file,
    parse_meminfo,
    resolve_effective_model_id,
    sha256_of,
    verify_file,
)


def test_abi_mapping():
    assert abi_from_machine("aarch64") == "arm64-v8a"
    assert abi_from_machine("armv7l") == "armeabi-v7a"
    assert abi_from_machine("x86_64") == "x86_64"
    assert abi_from_machine(None) == "unknown"


def test_parse_meminfo():
    text = "MemTotal:       8063744 kB\nMemFree:         123456 kB\n"
    assert parse_meminfo(text) == 8063744 * 1024
    assert parse_meminfo("garbage") is None


def test_detect_device_injected():
    info = detect_device(machine="aarch64", meminfo_text="MemTotal: 4194304 kB\n",
                          statvfs_path="/nonexistent-path-xyz")
    assert info.abi == "arm64-v8a"
    assert info.ram_mb == 4194304 // 1024


def test_catalog_entries_well_formed():
    for model in CATALOG:
        assert model.id in CATALOG_BY_ID
        assert model.repo and model.filename.endswith(".gguf")
        assert model.approx_size_bytes > 100_000_000
        assert model.min_ram_mb >= 1024
        assert model.license
        assert model.url.endswith(model.filename)


def test_device_fits():
    tiny = DeviceInfo(abi="arm64-v8a", total_ram_bytes=2 * 1024**3, free_bytes=10 * 1024**3)
    small = CATALOG_BY_ID["qwen2.5-1.5b-q4km"]
    big = CATALOG_BY_ID["qwen2.5-7b-q4km"]
    assert tiny.fits(small)
    assert not tiny.fits(big)


def test_verify_file(tmp_path):
    path = tmp_path / "model.gguf"
    path.write_bytes(b"GGUF" + b"\x00" * 100)
    assert verify_file(path, expected_size=104)
    assert not verify_file(path, expected_size=99)
    assert verify_file(path, expected_sha256=sha256_of(path))
    assert not verify_file(path, expected_sha256="0" * 64)
    assert not verify_file(tmp_path / "missing.gguf")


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


def test_download_file_ok(tmp_path):
    payload = b"hello-model" * 100
    dest = tmp_path / "m.gguf"
    download_file("https://example.test/m.gguf", dest,
                  opener=lambda req, timeout: FakeResponse(payload))
    assert dest.read_bytes() == payload
    assert not (tmp_path / "m.gguf.part").exists()


def test_download_cancel_removes_part(tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Exception, match="cancelled"):
        download_file("https://example.test/m.gguf", tmp_path / "m.gguf",
                      opener=lambda req, timeout: FakeResponse(b"x" * 10), cancel=cancel)
    assert not (tmp_path / "m.gguf.part").exists()
    assert not (tmp_path / "m.gguf").exists()


def test_resolve_effective_model_id():
    installed = {"qwen2.5-1.5b-q4km", "qwen2.5-3b-q4km"}
    # Per-contact choice wins when installed.
    assert resolve_effective_model_id("qwen2.5-3b-q4km", "qwen2.5-1.5b-q4km", installed) == "qwen2.5-3b-q4km"
    # No per-contact choice -> global.
    assert resolve_effective_model_id(None, "qwen2.5-1.5b-q4km", installed) == "qwen2.5-1.5b-q4km"
    # Per-contact model was deleted -> fall back to global.
    assert resolve_effective_model_id("qwen2.5-7b-q4km", "qwen2.5-1.5b-q4km", installed) == "qwen2.5-1.5b-q4km"
    # Nothing selected anywhere.
    assert resolve_effective_model_id(None, None, installed) is None


def test_model_manager(tmp_path):
    manager = ModelManager(tmp_path / "models")
    model = CATALOG_BY_ID["qwen2.5-1.5b-q4km"]
    assert not manager.is_installed(model)
    manager.path_for(model).parent.mkdir(parents=True)
    manager.path_for(model).write_bytes(b"fake")
    assert manager.is_installed(model)
    manager.select(model.id)
    assert manager.selected() is model
    assert manager.delete(model)
    assert manager.selected_model_id is None
