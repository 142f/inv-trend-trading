"""infra/locking：跨进程发布锁的获取/释放/超时/陈旧回收（真实文件，无网络）。"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from inv_trend.infra.locking import FileLock, _owner_process_state, _same_file_state, _windows_process_state


DEAD_PID = 999_999  # 不存在的进程：Windows 下 OpenProcess 会失败并返回"已死"


def _write_lock_file(path: Path, payload: dict | str, *, age_seconds: float = 0.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else json.dumps(payload)
    path.write_text(text, encoding="utf-8")
    if age_seconds:
        stamp = time.time() - age_seconds
        os.utime(path, (stamp, stamp))


def test_acquire_writes_owner_payload_and_release_keeps_file_identity(tmp_path: Path) -> None:
    lock = FileLock(tmp_path / "p.lock", timeout=2.0)

    lock.acquire()
    # Windows 字节锁会阻止同进程再读该文件，所以只能在释放后校验落在盘上的归属信息。
    token = lock._token
    assert lock._acquired is True
    lock.release()

    assert lock._acquired is False
    assert lock._token is None
    payload = json.loads(lock.path.read_text(encoding="utf-8"))
    assert payload["pid"] == os.getpid()
    assert payload["token"] == token


def test_lock_is_not_reentrant(tmp_path: Path) -> None:
    lock = FileLock(tmp_path / "p.lock", timeout=2.0)
    lock.acquire()
    try:
        with pytest.raises(RuntimeError, match="not reentrant"):
            lock.acquire()
    finally:
        lock.release()


def test_second_acquire_times_out_while_held(tmp_path: Path) -> None:
    first = FileLock(tmp_path / "p.lock", timeout=2.0)
    second = FileLock(tmp_path / "p.lock", timeout=0.2, poll_interval=0.02)

    first.acquire()
    try:
        with pytest.raises(TimeoutError, match="timed out acquiring publication lock"):
            second.acquire()
    finally:
        first.release()

    second.acquire()
    second.release()


def test_context_manager_releases(tmp_path: Path) -> None:
    lock = FileLock(tmp_path / "p.lock", timeout=2.0)

    with lock as acquired:
        assert acquired is lock
        assert lock._acquired is True

    assert lock._acquired is False


def test_release_without_acquire_is_noop(tmp_path: Path) -> None:
    FileLock(tmp_path / "p.lock").release()


def test_stale_lock_of_a_dead_process_is_reclaimed(tmp_path: Path) -> None:
    path = tmp_path / "p.lock"
    _write_lock_file(path, {"pid": DEAD_PID, "token": "old", "created_at": 0})

    lock = FileLock(path, timeout=2.0, stale_after=0.0)
    lock.acquire()
    lock.release()

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["pid"] == os.getpid()


def test_lock_of_the_live_owner_is_never_evicted(tmp_path: Path) -> None:
    """陈旧回收逻辑只能回收"确认已死"或"长久无法判定"的锁。"""

    path = tmp_path / "p.lock"
    _write_lock_file(path, {"pid": os.getpid(), "token": "mine"}, age_seconds=10_000)

    FileLock(path, stale_after=0.0)._remove_if_stale()

    assert path.exists(), "活着的持有者（即便文件很旧）不得被抢锁"


def test_windows_acquire_blocks_a_second_holder(tmp_path: Path) -> None:
    """Windows 侧由内核字节锁提供互斥（不看陈旧规则）。"""

    path = tmp_path / "p.lock"
    holder = FileLock(path, timeout=2.0)
    waiter = FileLock(path, timeout=0.15, poll_interval=0.02)

    holder.acquire()
    try:
        with pytest.raises(TimeoutError):
            waiter.acquire()
    finally:
        holder.release()

    waiter.acquire()
    waiter.release()


def test_unreadable_owner_file_is_reclaimed_only_after_stale_after(tmp_path: Path) -> None:
    path = tmp_path / "p.lock"
    _write_lock_file(path, "{not json", age_seconds=10_000)
    lock = FileLock(path, stale_after=1.0)
    lock._remove_if_stale()
    assert not path.exists()

    _write_lock_file(path, "{not json", age_seconds=0.0)
    lock = FileLock(path, stale_after=600.0)
    lock._remove_if_stale()
    assert path.exists(), "无法解析但很新的锁不能被抢走"


def test_owner_process_state_reports_alive_dead_and_unknown() -> None:
    assert _owner_process_state({"pid": os.getpid()}) is True
    assert _owner_process_state({"pid": DEAD_PID}) is False
    assert _owner_process_state({"pid": 0}) is None
    assert _owner_process_state({"pid": "abc"}) is None
    assert _owner_process_state("not a dict") is None
    assert _owner_process_state({}) is None


def test_windows_process_state_probes_without_signalling() -> None:
    assert _windows_process_state(os.getpid()) is True
    assert _windows_process_state(DEAD_PID) is False


def test_same_file_state_compares_identity_size_and_mtime(tmp_path: Path) -> None:
    path = tmp_path / "p.lock"
    _write_lock_file(path, {"pid": 1})
    first = path.stat()
    assert _same_file_state(first, path.stat()) is True

    _write_lock_file(path, {"pid": 1, "extra": True})
    assert _same_file_state(first, path.stat()) is False
