"""JSON object reading with explicit error semantics.

Split out of infra.文件操作 so that module keeps a single responsibility
(durable publication of bytes). Callers translate the two error classes below
into their own domain error and keep their contract wording.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_json_object(path: Any) -> dict[str, Any]:
    """Parse a JSON object, keeping the plain file-read error semantics.

    Missing files propagate FileNotFoundError; unparseable content and
    non-object roots raise ValueError.

    Duck-typed path objects (e.g. the catalog-backed CatalogPath) are used as
    given: coercing them to pathlib.Path would drop their virtual redirection.
    """

    source = path if callable(getattr(path, "read_text", None)) else Path(path)
    text = source.read_text(encoding="utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {source}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object: {source}")
    return value


__all__ = ["read_json_object"]
