"""cli/静态展示：list 与 export 的进程内路径（写入临时目录，不碰仓库产物）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_trend.cli import 静态展示 as static_cli
from inv_trend.cli.静态展示 import PAGES


def test_list_json_emits_the_fixed_pages(capsys: pytest.CaptureFixture[str]) -> None:
    code = static_cli.main(["list", "--json"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload
    assert all("id" in item for item in payload)


def test_export_single_page_writes_into_the_given_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """--output 是**目录**：页面文件写在它下面，文件名由页面 id 决定。"""

    page = PAGES[0]
    output_dir = tmp_path / "export"

    code = static_cli.main(["export", "--output", str(output_dir), "--page", page.id, "--root", str(tmp_path)])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    written = [Path(item) for item in payload["written"]]
    assert written
    assert all(path.is_file() for path in written)
    assert all(output_dir in path.parents for path in written)


def test_serve_rejects_an_out_of_range_port(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = static_cli.main(["serve", "--port", "0", "--root", str(tmp_path)])

    assert code != 0
    assert "port" in capsys.readouterr().err.lower()
