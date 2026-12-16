"""Content-addressed objects and recoverable file-before-database publication.

The `Storage` base class lives in :mod:`inv_trend.storage.仓储基类`; this module keeps the
public import path (`Storage`, `StorageIntegrityError`) plus the explicit `open_storage` factory.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from inv_trend.infra.backend import V3_AUTHORITY, V3_AUTHORITY_PATH, resolve_authority
from .仓储基类 import Storage, StorageIntegrityError

__all__ = ["Storage", "StorageIntegrityError", "open_storage", "parquet_bytes", "project_root"]


def open_storage(root=".", *, backend="auto"):
    """Open the legacy or v3 result authority explicitly."""
    if backend not in {"auto", "legacy", "v3"}:
        raise ValueError("backend must be 'auto', 'legacy' or 'v3'")

    project_root = Path(root).resolve()
    authority_path = project_root / "data" / V3_AUTHORITY_PATH
    has_v3 = resolve_authority(project_root, project_scoped=True) == V3_AUTHORITY
    selected = "v3" if backend == "auto" and has_v3 else backend
    if selected == "auto":
        selected = "legacy"
    if selected == "v3":
        if not has_v3:
            raise StorageIntegrityError(f"v3 authority is missing: {authority_path}")
        from .统一仓库适配_v3 import DatabaseStorage
        return DatabaseStorage(project_root)
    if has_v3:
        raise StorageIntegrityError("legacy backend cannot be opened over a v3 authority")
    instance = object.__new__(Storage)
    Storage.__init__(instance, project_root)
    return instance



def parquet_bytes(frame):
    import pyarrow as pa
    import pyarrow.parquet as pq
    frame = frame.copy()
    for col in frame.columns:
        if str(frame[col].dtype).startswith("datetime64"):
            import pandas as pd
            frame[col] = pd.to_datetime(frame[col], utc=True)
    frame = frame.reindex(sorted(frame.columns), axis=1)
    table = pa.Table.from_pandas(frame, preserve_index=False)
    schema = table.schema.remove_metadata()
    sh = hashlib.sha256(schema.serialize().to_pybytes()).hexdigest()
    table = table.replace_schema_metadata({b"schema_version": b"3", b"schema_hash": sh.encode()})
    buf = pa.BufferOutputStream()
    pq.write_table(table, buf, compression="zstd", row_group_size=122880)
    return buf.getvalue().to_pybytes()


def project_root(output):
    path = Path(output).resolve()
    for candidate in (path, *path.parents):
        if candidate.name == "outputs":
            return candidate.parent
    # Explicit output roots (including tests) retain isolated storage state.
    return path.parent

