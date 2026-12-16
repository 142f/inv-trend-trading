from __future__ import annotations

import io
from urllib.error import URLError

import pytest

import inv_trend.data.providers as providers


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_broken_system_proxy_falls_back_to_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"direct": 0}

    def broken(request, timeout):
        raise URLError(FileNotFoundError("no such file or directory"))

    def direct(request, *, timeout):
        calls["direct"] += 1
        return _Response(b"payload")

    monkeypatch.setattr(providers, "urlopen", broken)
    monkeypatch.setattr(providers, "_direct_urlopen", direct)
    assert providers.get_bytes_with_retry("https://example.invalid/x", timeout=1) == b"payload"
    assert calls["direct"] == 1


def test_other_network_errors_are_not_silently_bypassed(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(request, timeout):
        raise URLError(TimeoutError("timed out"))

    def direct(request, *, timeout):
        raise AssertionError("direct fallback must not run for a plain timeout")

    monkeypatch.setattr(providers, "urlopen", broken)
    monkeypatch.setattr(providers, "_direct_urlopen", direct)
    with pytest.raises(URLError):
        providers.get_bytes_with_retry("https://example.invalid/x", timeout=1, retries=1)
