"""快照读取层：文件即真源，带 mtime 缓存，缺失即报错而不编造。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any


class SnapshotMissing(RuntimeError):
    """快照目录或文件缺失。"""


class SnapshotStore:
    """线程安全的只读快照仓储。"""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)
        self._lock = threading.Lock()
        self._cache: dict[Path, tuple[float, Any]] = {}

    @property
    def root(self) -> Path:
        return self._root

    def _read(self, path: Path) -> Any:
        with self._lock:
            cached = self._cache.get(path)
            if cached is not None:
                mtime, payload = cached
                if path.exists() and path.stat().st_mtime == mtime:
                    return payload
        if not path.is_file():
            raise SnapshotMissing(f"快照文件缺失: {path}")
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        with self._lock:
            self._cache[path] = (path.stat().st_mtime, payload)
        return payload

    def meta(self) -> dict:
        return self._read(self._root / "meta.json")

    def quotes(self) -> dict:
        return self._read(self._root / "quotes.json")

    def quote_rows(self) -> list[dict]:
        return list(self.quotes().get("rows") or [])

    def indices(self) -> list[dict]:
        path = self._root / "indices.json"
        if not path.is_file():
            return []
        return list(self._read(path).get("rows") or [])

    def kline(self, market: str, symbol: str) -> dict:
        safe_market = _safe(market)
        safe_symbol = _safe(symbol)
        path = self._root / "kline" / safe_market / f"{safe_symbol}.json"
        return self._read(path)

    def validation(self) -> dict:
        path = self._root / "validation.json"
        return self._read(path) if path.is_file() else {}

    def exists(self) -> bool:
        return (self._root / "meta.json").is_file()


def _safe(token: str) -> str:
    cleaned = "".join(ch for ch in str(token) if ch.isalnum() or ch in {"-", "_", "."})
    if not cleaned or cleaned != str(token):
        raise SnapshotMissing(f"非法代码: {token!r}")
    return cleaned
