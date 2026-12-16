"""infra.文件操作.read_json_object：单一 JSON 解析入口的契约。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_trend.infra.json_io import read_json_object
from inv_trend.infra.文件操作 import read_json_object as read_json_object_reexported


def test_reads_a_json_object(tmp_path: Path) -> None:
    path = tmp_path / "payload.json"
    path.write_text(json.dumps({"a": 1}), encoding="utf-8")

    assert read_json_object(path) == {"a": 1}


def test_文件操作_reexports_the_same_function() -> None:
    """旧导入路径必须继续可用（兼容壳），且是同一个函数对象。"""

    assert read_json_object_reexported is read_json_object


def test_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_json_object(tmp_path / "absent.json")


def test_invalid_json_and_non_object_raise_value_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    listed = tmp_path / "list.json"
    listed.write_text("[1, 2]", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid JSON"):
        read_json_object(broken)
    with pytest.raises(ValueError, match="expected a JSON object"):
        read_json_object(listed)


def test_duck_typed_path_object_is_not_coerced(tmp_path: Path) -> None:
    """Virtual paths (e.g. catalog-backed) must keep their own read_text."""

    class VirtualPath:
        def __init__(self) -> None:
            self.calls = 0

        def read_text(self, encoding: str = "utf-8") -> str:
            self.calls += 1
            return '{"virtual": true}'

    virtual = VirtualPath()

    assert read_json_object(virtual) == {"virtual": True}  # type: ignore[arg-type]
    assert virtual.calls == 1
