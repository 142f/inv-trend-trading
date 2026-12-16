"""配置与代码分离：快照目录、前端目录、采样口径全部来自环境变量或 config/。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SNAPSHOT_ROOT = REPO_ROOT / "data" / "snapshots"
DEFAULT_FRONTEND_DIR = REPO_ROOT / "frontend"


@dataclass(frozen=True)
class WebApiSettings:
    """API 运行参数。默认值面向本地只读预览。"""

    snapshot_root: Path = DEFAULT_SNAPSHOT_ROOT
    frontend_dir: Path = DEFAULT_FRONTEND_DIR
    snapshot_name: str = "latest"
    cache_ttl_seconds: float = 5.0
    max_quote_rows: int = 1000
    max_kline_bars: int = 2000

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> WebApiSettings:
        env = os.environ if env is None else env
        return cls(
            snapshot_root=Path(env.get("INV_SNAPSHOT_ROOT", DEFAULT_SNAPSHOT_ROOT)),
            frontend_dir=Path(env.get("INV_FRONTEND_DIR", DEFAULT_FRONTEND_DIR)),
            snapshot_name=env.get("INV_SNAPSHOT_NAME", "latest"),
            cache_ttl_seconds=float(env.get("INV_API_CACHE_TTL", "5")),
            max_quote_rows=int(env.get("INV_API_MAX_ROWS", "1000")),
            max_kline_bars=int(env.get("INV_API_MAX_BARS", "2000")),
        )

    def snapshot_dir(self) -> Path:
        """latest 为软链接式的目录名映射：优先 <root>/latest，否则最新日期目录。"""
        direct = self.snapshot_root / self.snapshot_name
        if direct.is_dir():
            return direct
        if not self.snapshot_root.is_dir():
            return direct
        candidates = sorted(p for p in self.snapshot_root.iterdir() if p.is_dir() and not p.name.startswith("_"))
        return candidates[-1] if candidates else direct
