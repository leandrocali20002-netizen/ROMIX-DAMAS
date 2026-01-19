from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Lock
from typing import Any, Callable

_LOCKS: dict[Path, Lock] = {}


def _get_lock(path: Path) -> Lock:
    key = path.resolve()
    if key not in _LOCKS:
        _LOCKS[key] = Lock()
    return _LOCKS[key]


class JsonStore:
    def __init__(self, path: Path, default: Any):
        self.path = path
        self.default = default
        self.lock = _get_lock(path)

    def ensure_exists(self, initial: Any | None = None) -> None:
        if self.path.exists():
            return
        payload = self.default if initial is None else initial
        self.write(payload)

    def _read_unlocked(self) -> Any:
        if not self.path.exists():
            return self.default
        try:
            raw = self.path.read_text(encoding="utf-8")
            if not raw.strip():
                return self.default
            return json.loads(raw)
        except Exception:
            return self.default

    def read(self) -> Any:
        with self.lock:
            return self._read_unlocked()

    def _write_unlocked(self, data: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.path)

    def write(self, data: Any) -> None:
        with self.lock:
            self._write_unlocked(data)

    def update(self, fn: Callable[[Any], Any]) -> Any:
        with self.lock:
            current = self._read_unlocked()
            updated = fn(current)
            self._write_unlocked(updated)
            return updated
