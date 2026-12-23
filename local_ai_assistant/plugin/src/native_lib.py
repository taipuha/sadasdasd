"""Downloadable libllama for Android (no NDK required).

The plugin previously needed a hand-built ``libllama.so`` from the Android
NDK. llama.cpp publishes official Android builds from release ``b9000``
onwards (``llama-<tag>-bin-android-arm64.tar.gz``), so the engine can be
downloaded instead. This module handles that download:

* fixed release tag and SHA-256 digest (pinned, verified before use);
* arm64-v8a only — official builds do not cover armeabi-v7a, where the
  NDK build path (``native/build.sh``) remains the fallback;
* extraction takes only ``*.so`` members and writes them flat by basename,
  so a hostile archive cannot traverse out of the destination directory;
* all extracted libraries are returned in dependency order (ggml base
  first, ``libllama.so`` last) for the engine's loader.
"""

from __future__ import annotations

import os
import tarfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

# Elyx loads this module as a package submodule, where flat imports fail;
# relative imports are required there. Flat fallback for plain loading.
try:
    from .model_catalog import DownloadError, download_file, sha256_of
except ImportError:  # pragma: no cover - non-Elyx loading path
    from model_catalog import DownloadError, download_file, sha256_of

LLAMA_TAG = "b9000"
NATIVE_ASSET_NAME = f"llama-{LLAMA_TAG}-bin-android-arm64.tar.gz"
NATIVE_ASSET_URL = (
    f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}/"
    f"{NATIVE_ASSET_NAME}"
)
# Digest published by the GitHub API for this release asset.
NATIVE_ASSET_SHA256 = (
    "0e3c34091f58cdcb29146654af6f60e7be016bf5fbfdd296431eaf0c00bfcdbc"
)
NATIVE_ASSET_SIZE = 63_963_370

SUPPORTED_DOWNLOAD_ABIS = ("arm64-v8a",)


def supports_download(abi: Optional[str]) -> bool:
    """True when an official prebuilt Android engine exists for *abi*."""
    return abi in SUPPORTED_DOWNLOAD_ABIS


def _load_order_key(path: Path) -> int:
    name = path.name
    if name == "libggml-base.so":
        return 0
    if name == "libggml.so":
        return 1
    if name == "libggml-cpu.so":
        return 2
    if name.startswith("libggml-"):
        return 3
    if name == "libllama.so":
        return 100
    return 50  # unknown libraries go before libllama


def find_native_libs(native_dir: str | os.PathLike[str]) -> List[Path]:
    """Return ``*.so`` files in *native_dir* in dependency load order."""
    directory = Path(native_dir)
    if not directory.is_dir():
        return []
    libs = [p for p in directory.iterdir() if p.is_file() and p.name.endswith(".so")]
    return sorted(libs, key=_load_order_key)


def has_engine(native_dir: str | os.PathLike[str]) -> bool:
    """True when *native_dir* contains a usable libllama.so."""
    return any(p.name == "libllama.so" for p in find_native_libs(native_dir))


def extract_native_libs(
    tarball_path: str | os.PathLike[str],
    dest_dir: str | os.PathLike[str],
) -> List[Path]:
    """Extract only ``*.so`` members from a llama.cpp Android tarball.

    Members are written flat by basename into *dest_dir*; archive entries
    with absolute paths or ``..`` components are ignored entirely.
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    extracted: List[Path] = []
    with tarfile.open(tarball_path, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile() or not member.name.endswith(".so"):
                continue
            parts = member.name.replace("\\", "/").split("/")
            if any(part in ("", ".", "..") for part in parts[:-1]):
                continue  # never trust nested/absolute paths
            source = tar.extractfile(member)
            if source is None:
                continue
            target = dest / Path(member.name).name
            target.write_bytes(source.read())
            extracted.append(target)
    return sorted(extracted, key=_load_order_key)


def download_native_lib(
    dest_dir: str | os.PathLike[str],
    *,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel: object = None,
    opener: Callable = None,
    timeout: float = 60.0,
) -> List[Path]:
    """Download, verify and extract the official Android engine.

    Raises :class:`DownloadCancelled` / :class:`DownloadError` from
    ``model_catalog.download_file``; raises :class:`ValueError` when the
    SHA-256 digest does not match the pinned release asset.
    """
    directory = Path(dest_dir)
    directory.mkdir(parents=True, exist_ok=True)
    tarball = directory / NATIVE_ASSET_NAME
    kwargs = {"progress_cb": progress_cb, "cancel": cancel, "timeout": timeout}
    if opener is not None:
        kwargs["opener"] = opener
    try:
        download_file(NATIVE_ASSET_URL, tarball, **kwargs)
    except Exception:
        tarball.unlink(missing_ok=True)
        raise
    if sha256_of(tarball) != NATIVE_ASSET_SHA256:
        tarball.unlink(missing_ok=True)
        raise DownloadError("libllama archive failed SHA-256 verification")
    try:
        extracted = extract_native_libs(tarball, directory)
    finally:
        tarball.unlink(missing_ok=True)
    if not any(p.name == "libllama.so" for p in extracted):
        raise DownloadError("libllama.so was not found inside the archive")
    return extracted


def delete_native_lib(native_dir: str | os.PathLike[str]) -> int:
    """Remove all ``*.so`` files from *native_dir*; returns the count."""
    removed = 0
    for path in find_native_libs(native_dir):
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed
