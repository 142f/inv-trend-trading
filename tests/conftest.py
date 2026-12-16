from __future__ import annotations

import os
import sys
from pathlib import Path

# 环境归一化：部分 Windows 环境把 "[::1]" 写进 NO_PROXY，httpx 会把方括号
# 当成端口分隔符并抛 InvalidURL（与业务无关）。此处仅清理方括号记号，保留等价的 "::1"。
_no_proxy = os.environ.get("NO_PROXY")
if _no_proxy:
    os.environ["NO_PROXY"] = ",".join(
        token.strip() for token in _no_proxy.replace("[", "").replace("]", "").split(",") if token.strip()
    )

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
