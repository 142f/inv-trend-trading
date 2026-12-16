"""storage/数据迁移_v3：Parquet footer 只读解析 + 迁移前置校验 + 幂等重入。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow", reason="parquet 迁移测试需要 pyarrow")
pq = pytest.importorskip("pyarrow.parquet", reason="parquet 迁移测试需要 pyarrow")

from inv_trend.infra.结构化存储_v3 import StoreError
from inv_trend.storage.数据迁移_v3 import migrate, parquet_footer, stage_of_key


def _parquet_bytes(tmp_path: Path, rows: int = 3) -> bytes:
    table = pa.table({"a": list(range(rows))})
    target = tmp_path / "x.parquet"
    pq.write_table(table, target)
    return target.read_bytes()


def test_parquet_footer_rejects_bad_magic() -> None:
    with pytest.raises(StoreError):
        parquet_footer(b"NOOO" + b"\x00" * 8 + b"PAR1")


def test_parquet_footer_rejects_impossible_footer_length() -> None:
    payload = b"PAR1" + b"\x00" * 8 + b"PAR1"
    forged = payload[:-8] + (10_000).to_bytes(4, "little") + b"PAR1"

    with pytest.raises(StoreError):
        parquet_footer(forged)


def test_parquet_footer_without_thrift_only_checks_the_envelope(tmp_path: Path) -> None:
    footer = parquet_footer(_parquet_bytes(tmp_path))

    # 本机未安装 thrift：只做魔数/长度校验，明确返回"仅校验外壳"而不是编造行数
    assert footer["rows_count"] is None
    assert footer["schema"]["inspection"] == "magic_only"


def test_stage_of_key_maps_each_lake_prefix() -> None:
    assert stage_of_key("raw/AAA/x.parquet") == "raw"
    assert stage_of_key("curated/AAA/x.parquet") == "processed"
    assert stage_of_key("features/AAA/x.parquet") == "features"
    assert stage_of_key("signals/AAA.json") == "signals"
    assert stage_of_key("backtests/x.json") == "backtests"
    assert stage_of_key("unknown/x.bin") == "metadata"


def test_migrate_rejects_missing_source(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        migrate(tmp_path / "absent", tmp_path / "dest")


def test_migrate_refuses_an_already_v3_source(tmp_path: Path) -> None:
    source = tmp_path / "src"
    (source / "metadata").mkdir(parents=True)
    (source / "metadata" / "研究目录_v3.sqlite3").write_bytes(b"x")

    with pytest.raises(StoreError):
        migrate(source, tmp_path / "dest")


def test_migrate_refuses_to_overwrite_in_place(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.json").write_text("{}", encoding="utf-8")

    with pytest.raises(StoreError):
        migrate(source, source)
    with pytest.raises(StoreError):
        migrate(source, source / "nested")


def test_migrate_imports_documents_and_objects_and_is_idempotent(tmp_path: Path) -> None:
    source = tmp_path / "src"
    (source / "curated").mkdir(parents=True)
    (source / "curated" / "doc.json").write_text(json.dumps({"k": 1}), encoding="utf-8")
    (source / "raw").mkdir()
    (source / "raw" / "bars.parquet").write_bytes(_parquet_bytes(tmp_path))
    destination = tmp_path / "dest"

    first = migrate(source, destination)
    assert first.get("reused") in (None, False)
    assert destination.is_dir()

    # 同一来源再迁一次：指纹一致 -> 复用已有库，不覆盖
    second = migrate(source, destination)
    assert second["reused"] is True

def test_migration_reexports_the_single_canonical_stage_mapping() -> None:
    from inv_trend.infra.结构化存储_v3 import stage_of_key as canonical
    from inv_trend.storage.数据迁移_v3 import stage_of_key as reexported

    # 迁移模块不再维护第二份 key->stage 映射；同一对象即单一真源。
    assert reexported is canonical

