"""Explicit data-authority entry point.

The `DataLake` legacy implementation lives in :mod:`inv_trend.data.数据湖基类`; this module keeps
the public import path and the explicit `open_data_lake` factory.
"""
from __future__ import annotations

from pathlib import Path

from inv_trend.infra.backend import V3_AUTHORITY, V3_AUTHORITY_PATH, resolve_authority
from .models import DataLineageError
from .数据湖基类 import (DataLake, _EXPECTED_VERSION_UNSET, _raise_on_conflicting_duplicates,
                     _safe, _validated_version, require_parquet, validate_v3_authority)

__all__ = ["DataLake", "open_data_lake", "validate_v3_authority", "require_parquet",
           "_safe", "_validated_version", "_EXPECTED_VERSION_UNSET", "_raise_on_conflicting_duplicates"]


def open_data_lake(root: str | Path = "data", *, backend: str = "auto", startup_check: bool = True) -> "DataLake":
    """Open one explicit data authority without silently falling back.

    ``auto`` recognizes a verified v3 database by its fixed authority path;
    otherwise the legacy catalog performs its existing marker validation.
    """
    if backend not in {"auto", "legacy", "v3"}:
        raise ValueError("backend must be 'auto', 'legacy' or 'v3'")

    root_path = Path(root)
    has_v3 = resolve_authority(root_path) == V3_AUTHORITY
    selected = "v3" if backend == "auto" and has_v3 else backend
    if selected == "auto":
        selected = "legacy"
    if selected == "v3":
        if not has_v3:
            raise DataLineageError(f"v3 authority is missing: {root_path / V3_AUTHORITY_PATH}")
        validate_v3_authority(root_path)
        from .数据湖适配_v3 import DatabaseDataLake
        return DatabaseDataLake(root_path, startup_check=startup_check)
    if has_v3:
        raise DataLineageError("legacy backend cannot be opened over a v3 authority")
    instance = object.__new__(DataLake)
    DataLake.__init__(instance, root_path, startup_check=startup_check)
    return instance

