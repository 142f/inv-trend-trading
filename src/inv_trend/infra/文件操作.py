"""Shared durable writes; callers retain their own serialization and overwrite policy.

JSON reading lives in infra.json_io and is re-exported here so that existing
imports keep working.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
from typing import Callable
from uuid import uuid4

from .json_io import read_json_object

__all__ = ["atomic_copy", "atomic_write", "read_json_object", "sync_directory"]


def sync_directory(path: Path) -> None:
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def atomic_copy(
    source: str | Path,
    destination: str | Path,
    *,
    replace: bool = True,
    directory_sync: Callable[[Path], None] = sync_directory,
) -> None:
    """Publish an existing file under a new name without a partial reader window.

    The temporary name carries the pid and a uuid so two publishers never share
    one scratch file, and the scratch file is removed on every failure path.
    """

    source = Path(source)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not replace and destination.exists():
        raise FileExistsError(destination)
    temporary = destination.with_name(
        f".{destination.name}.{os.getpid()}.{uuid4().hex}.tmp"
    )
    try:
        shutil.copyfile(source, temporary)
        if not replace and destination.exists():
            raise FileExistsError(destination)
        os.replace(temporary, destination)
        directory_sync(destination.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _long_path(path: Path) -> Path:
    """Windows: prefix paths near MAX_PATH so temp files can be created."""

    if os.name != "nt":
        return path
    text = str(path)
    if text.startswith("\\\\?\\"):
        return path
    absolute = os.path.abspath(text)
    if len(absolute) < 240:
        return path
    return Path("\\\\?\\" + absolute)


def atomic_write(
    path: str | Path,
    content: bytes,
    *,
    replace: bool = True,
    directory_sync: Callable[[Path], None] = sync_directory,
) -> None:
    path = Path(path)
    _long_path(path.parent).mkdir(parents=True, exist_ok=True)
    if not replace and path.exists():
        raise FileExistsError(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid4().hex}.tmp")
    try:
        with _long_path(temporary).open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if not replace and path.exists():
            raise FileExistsError(path)
        os.replace(_long_path(temporary), _long_path(path))
        directory_sync(path.parent)
    finally:
        temporary.unlink(missing_ok=True)
