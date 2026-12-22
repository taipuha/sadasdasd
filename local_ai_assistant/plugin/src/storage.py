"""JSON storage helpers.

Pure standard-library module. On device, paths come from ``file_utils``
(``get_plugins_dir()``); in tests, any ``pathlib.Path`` works. This module
never touches Telegram APIs and never logs message content.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional


class JsonStore:
    """Small thread-safe JSON document store with atomic writes.

    Writes go to ``<path>.tmp`` first and are then renamed over the target,
    so a crash mid-write cannot corrupt the previous good copy.
    """

    def __init__(self, path: str | os.PathLike[str], default: Any = None):
        self.path = Path(path)
        self.default = default if default is not None else {}
        self._lock = threading.RLock()
        self._data: Any = self._load()

    def _load(self) -> Any:
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except FileNotFoundError:
            return self.default
        except (json.JSONDecodeError, OSError):
            # Corrupt file: fall back to the default rather than crash.
            # The next save() will overwrite it with valid JSON.
            return self.default

    def data(self) -> Any:
        """Return the live document (mutate via :meth:`save`)."""
        with self._lock:
            return self._data

    def save(self, data: Any = None) -> None:
        """Persist *data* (or the current in-memory document)."""
        with self._lock:
            if data is not None:
                self._data = data
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if isinstance(self._data, dict):
                return self._data.get(key, default)
            return default

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            if not isinstance(self._data, dict):
                self._data = {}
            self._data[key] = value
            self.save()

    def delete(self) -> bool:
        """Remove the backing file. Returns True if it existed."""
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False

    @property
    def exists(self) -> bool:
        return self.path.exists()


def read_json_file(path: str | os.PathLike[str], default: Any = None) -> Any:
    try:
        with Path(path).open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def write_json_file(path: str | os.PathLike[str], data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
