"""数据湖读取契约：实现必须结构性满足 LakeView，且协议本身不依赖实现层。"""

from __future__ import annotations

import ast
from pathlib import Path

from inv_trend.data import 数据湖协议_v1 as proto
from inv_trend.data.storage import open_data_lake


def test_legacy_lake_provides_every_shared_member(tmp_path):
    lake = open_data_lake(tmp_path / "lake", backend="legacy")
    shared = [
        "root", "catalog", "_resolve_root_relative", "current_version", "curated_version_path",
        "_current_catalog_row", "lock", "publish_curated", "activate_curated", "write_frame",
        "write_json", "review",
    ]
    missing = [name for name in shared if not hasattr(lake, name)]
    assert missing == []
    # store 只有 v3 实现挂载，协议里标注为可选
    assert not hasattr(lake, "store")


def test_protocol_module_is_a_leaf():
    """协议必须留在叶子里：一旦它 import data 内部实现，环就会回来。"""
    source = Path(proto.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    internal = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            internal.append(node.module or "")
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("inv_trend."):
            internal.append(node.module)
    assert internal == [], internal


def test_lineage_and_review_depend_on_the_protocol_not_the_implementation():
    root = Path(proto.__file__).parent
    for name in ("lineage.py", "review.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "from .数据湖协议_v1 import LakeView" in text
        assert "from .storage import DataLake" not in text
        assert "lake: LakeView" in text
