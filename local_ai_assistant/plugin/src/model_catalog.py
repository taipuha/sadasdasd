"""Model catalog, device detection and downloading (stdlib only).

Models are GGUF files fetched over HTTPS from Hugging Face. No message
content ever leaves the device: only the model file itself is downloaded.

Integrity: the download is written to ``<file>.part`` and only promoted
once its size matches the server's ``Content-Length`` (and the catalog
size, when known). A user-supplied SHA-256 is verified when provided.
Finally the plugin runs a ``health_check`` load + 4-token generation.
"""

from __future__ import annotations

import hashlib
import os
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

# ---------------------------------------------------------------------------
# Catalog entries. Sizes are approximate (quantisation dependent) and are
# used only for free-space pre-checks and UI display; the real size is
# verified from the HTTP response after download.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str
    repo: str
    filename: str
    approx_size_bytes: int
    min_ram_mb: int
    license: str
    description: str
    recommended_abis: tuple = ("arm64-v8a", "armeabi-v7a")
    sha256: Optional[str] = None  # fill in from HF LFS metadata when known

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/main/{self.filename}"

    @property
    def source(self) -> str:
        return f"https://huggingface.co/{self.repo}"


CATALOG: List[ModelInfo] = [
    ModelInfo(
        id="qwen2.5-1.5b-q4km",
        name="Qwen2.5 1.5B Instruct (Q4_K_M)",
        repo="bartowski/Qwen2.5-1.5B-Instruct-GGUF",
        filename="Qwen2.5-1.5B-Instruct-Q4_K_M.gguf",
        approx_size_bytes=1_012_797_952,
        min_ram_mb=2048,
        license="Apache-2.0",
        description="Lightweight multilingual model, good Russian support. "
                    "Best for devices with 2-4 GB of RAM.",
    ),
    ModelInfo(
        id="qwen2.5-3b-q4km",
        name="Qwen2.5 3B Instruct (Q4_K_M)",
        repo="bartowski/Qwen2.5-3B-Instruct-GGUF",
        filename="Qwen2.5-3B-Instruct-Q4_K_M.gguf",
        approx_size_bytes=1_932_000_000,
        min_ram_mb=4096,
        license="Apache-2.0",
        description="Better quality replies. Needs at least 4 GB of RAM.",
    ),
    ModelInfo(
        id="qwen2.5-7b-q4km",
        name="Qwen2.5 7B Instruct (Q4_K_M)",
        repo="bartowski/Qwen2.5-7B-Instruct-GGUF",
        filename="Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        approx_size_bytes=4_681_000_000,
        min_ram_mb=8192,
        license="Apache-2.0",
        description="Highest quality. Only for devices with 8 GB+ of RAM; "
                    "generation will be slow on many phones.",
    ),
    ModelInfo(
        id="llama-3.2-1b-q4km",
        name="Llama 3.2 1B Instruct (Q4_K_M)",
        repo="bartowski/Llama-3.2-1B-Instruct-GGUF",
        filename="Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        approx_size_bytes=799_897_856,
        min_ram_mb=2048,
        license="Llama Community License",
        description="Small English-centric model. Weaker in Russian than Qwen.",
    ),
]

CATALOG_BY_ID: Dict[str, ModelInfo] = {m.id: m for m in CATALOG}


# ---------------------------------------------------------------------------
# Device detection (pure helpers, injectable for tests)
# ---------------------------------------------------------------------------

_ABI_MAP = {
    "aarch64": "arm64-v8a",
    "arm64": "arm64-v8a",
    "armv7l": "armeabi-v7a",
    "armv7-a": "armeabi-v7a",
    "x86_64": "x86_64",
    "x86": "x86",
}


def abi_from_machine(machine: Optional[str]) -> str:
    return _ABI_MAP.get((machine or "").strip().lower(), "unknown")


def parse_meminfo(text: str) -> Optional[int]:
    """Return total RAM in bytes from /proc/meminfo content, or None."""
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2:
                try:
                    return int(parts[1]) * 1024  # values are in kB
                except ValueError:
                    return None
    return None


@dataclass
class DeviceInfo:
    abi: str
    total_ram_bytes: Optional[int]
    free_bytes: Optional[int]

    @property
    def ram_mb(self) -> Optional[int]:
        return None if self.total_ram_bytes is None else self.total_ram_bytes // (1024 * 1024)

    def fits(self, model: ModelInfo) -> bool:
        if self.total_ram_bytes is not None and self.ram_mb < model.min_ram_mb:
            return False
        if self.free_bytes is not None and self.free_bytes < model.approx_size_bytes * 11 // 10:
            return False
        return True


def detect_device(
    *,
    machine: Optional[str] = None,
    meminfo_text: Optional[str] = None,
    statvfs_path: Optional[str] = None,
) -> DeviceInfo:
    if machine is None:
        try:
            machine = os.uname().machine
        except (AttributeError, OSError):
            machine = None
    if meminfo_text is None:
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                meminfo_text = fh.read()
        except OSError:
            meminfo_text = ""
    free_bytes = None
    if statvfs_path is None:
        statvfs_path = "/data/user/0/com.exteragram.messenger/files"
    try:
        st = os.statvfs(statvfs_path)
        free_bytes = st.f_bavail * st.f_frsize
    except OSError:
        free_bytes = None
    return DeviceInfo(
        abi=abi_from_machine(machine),
        total_ram_bytes=parse_meminfo(meminfo_text or ""),
        free_bytes=free_bytes,
    )


# ---------------------------------------------------------------------------
# Downloading
# ---------------------------------------------------------------------------


class DownloadCancelled(Exception):
    pass


class DownloadError(RuntimeError):
    pass


ProgressCallback = Callable[[int, int], None]  # (bytes_done, total_bytes)


def download_file(
    url: str,
    dest: str | os.PathLike[str],
    *,
    progress_cb: Optional[ProgressCallback] = None,
    cancel: Optional[threading.Event] = None,
    chunk_size: int = 1024 * 256,
    opener: Callable = urllib.request.urlopen,
    timeout: float = 60.0,
) -> Path:
    """Download *url* to *dest* via a ``.part`` file; verify size; rename.

    Cancellation is checked between chunks; on cancel the ``.part`` file is
    removed and :class:`DownloadCancelled` is raised.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    request = urllib.request.Request(url, headers={"User-Agent": "exteraGram-local-ai-assistant"})
    try:
        response = opener(request, timeout=timeout)
    except urllib.error.URLError as exc:
        raise DownloadError(f"Download failed: {exc}") from exc

    try:
        total = int(response.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        total = 0

    done = 0
    try:
        with response, part.open("wb") as fh:
            while True:
                if cancel is not None and cancel.is_set():
                    part.unlink(missing_ok=True)
                    raise DownloadCancelled("Download cancelled by user")
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress_cb is not None:
                    progress_cb(done, total)
    except urllib.error.URLError as exc:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Download interrupted: {exc}") from exc

    if total and done != total:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Size mismatch: expected {total} bytes, got {done}")
    os.replace(part, dest)
    return dest


def sha256_of(path: str | os.PathLike[str], *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            block = fh.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def verify_file(
    path: str | os.PathLike[str],
    *,
    expected_size: Optional[int] = None,
    expected_sha256: Optional[str] = None,
) -> bool:
    """Integrity check: existence, optional size, optional SHA-256."""
    try:
        st = Path(path).stat()
    except OSError:
        return False
    if expected_size is not None and st.st_size != expected_size:
        return False
    if expected_sha256:
        return sha256_of(path).lower() == expected_sha256.lower()
    return True


def resolve_effective_model_id(
    contact_model_id: Optional[str],
    global_model_id: Optional[str],
    installed_ids: set,
) -> Optional[str]:
    """Pick the model for a contact.

    A per-contact choice wins only when that model is actually installed;
    otherwise fall back to the global selection (which may itself be None).
    """
    if contact_model_id and contact_model_id in installed_ids:
        return contact_model_id
    return global_model_id


@dataclass
class ModelManager:
    """Tracks installed model files under a local directory."""

    install_dir: str | os.PathLike[str]
    selected_model_id: Optional[str] = None

    def path_for(self, model: ModelInfo) -> Path:
        return Path(self.install_dir) / model.filename

    def is_installed(self, model: ModelInfo) -> bool:
        return self.path_for(model).is_file()

    def installed(self) -> List[ModelInfo]:
        return [m for m in CATALOG if self.is_installed(m)]

    def select(self, model_id: Optional[str]) -> None:
        self.selected_model_id = model_id

    def selected(self) -> Optional[ModelInfo]:
        if self.selected_model_id:
            return CATALOG_BY_ID.get(self.selected_model_id)
        return None

    def delete(self, model: ModelInfo) -> bool:
        path = self.path_for(model)
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        except OSError:
            return False
        if self.selected_model_id == model.id:
            self.selected_model_id = None
        return True
