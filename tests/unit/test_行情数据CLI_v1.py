"""行情数据 CLI 的每条子命令都接到服务层（用假服务，不碰真实数据目录）。"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from inv_trend.cli import market_data as cli


class _Manifest:
    def __init__(self, tag="run-1"):
        self.tag = tag

    def to_dict(self):
        return {"run_id": self.tag}


class _Lake:
    def __init__(self):
        self.calls = []

    def check_current_consistency(self, *, raise_on_error=True):
        self.calls.append(("check", raise_on_error))
        return {"ok": True}

    def list_versions(self, symbol, timeframe):
        return [{"version": "v1", "symbol": symbol}]

    def rollback(self, symbol, timeframe, version, reason):
        self.calls.append(("rollback", symbol, timeframe, version, reason))

    def repair_current(self, symbol, timeframe):
        return self.pending

    def list_reviews(self):
        return [{"run_id": "r1", "status": "pending"}]

    pending = {"action": "kept"}


class FakeService:
    last = None

    def __init__(self, root, providers=None, startup_check=True):
        self.root = root
        self.providers = providers
        self.startup_check = startup_check
        self.lake = _Lake()
        self.instruments = {"AAA": SimpleNamespace(instrument_id="AAA-D1", primary_source="binance",
                                                   venue="X", asset_class="crypto", session="24x7")}
        FakeService.last = self

    def ingest(self, symbol, timeframe, start, end):
        return _Manifest("ingest")

    def update(self, symbol, timeframe, end=None):
        return _Manifest("update")

    def update_gaps(self, symbol, timeframe, end=None):
        return [_Manifest("gap1"), _Manifest("gap2")]

    def missing_intervals(self, symbol, timeframe, end=None):
        return [{"start": "2026-01-01", "end": "2026-01-03"}]

    def reprocess_raw(self, symbol, timeframe, run_id):
        return _Manifest("reprocess:" + run_id)

    def update_many(self, symbols, timeframe, end=None):
        return {s: "ok" for s in symbols}

    def status(self, symbol, timeframe):
        return {"symbol": symbol, "timeframe": timeframe}

    def coverage(self, symbol, timeframe):
        return {"rows": 3}

    def load_bars(self, symbol, timeframe):
        return [1, 2, 3]

    def verify_catalog(self):
        return {"ok": True}

    def repair_current_lineage(self, symbol, timeframe):
        return {"action": "repaired"}

    def reopen_review(self, run_id, reason, actor=None):
        return "reopened " + run_id

    def approve_review(self, run_id, reason, *, actor=None, decision=None):
        return "approved " + run_id + " " + str(decision)

    def reject_review(self, run_id, reason, *, actor=None):
        return "rejected " + run_id

    def update_qqq_holdings(self, provider, snapshot_date):
        return "qqq-ok"

    def update_holdings(self, provider, snapshot_date=None, top=50):
        return SimpleNamespace(fund="QQQ", rows=list(range(top)))

    def sync_holdings_universe(self, *, timeframe, start, end):
        return {"timeframe": timeframe, "start": start.isoformat(), "end": end.isoformat()}


@pytest.fixture()
def run_cli(monkeypatch, capsys):
    monkeypatch.setattr(cli, "HistoricalDataService", FakeService)
    monkeypatch.setattr(cli, "create_default_providers", lambda csv=None: {"csv": csv})
    monkeypatch.setattr(cli, "audit_universe", lambda root, symbols, timeframe: {"audited": symbols})
    monkeypatch.setattr(cli, "migrate_legacy_csv", lambda src, root: {"migrated": 1})

    def _run(*argv):
        monkeypatch.setattr(sys, "argv", ["inv-trend-market-data", *argv])
        cli.main()
        return capsys.readouterr().out

    return _run


def test_migrate_legacy_runs_before_service_construction(run_cli, monkeypatch):
    monkeypatch.setattr(cli, "HistoricalDataService", lambda *a, **k: pytest.fail("不应构造服务"))
    out = run_cli("--root", "tmp", "migrate-legacy", "--input", "raw")
    assert '"migrated": 1' in out


def test_doctor_exits_zero_when_consistent(run_cli, capsys):
    with pytest.raises(SystemExit) as excinfo:
        run_cli("--root", "tmp", "doctor")
    assert excinfo.value.code == 0
    assert '"ok": true' in capsys.readouterr().out


def test_download_and_update_paths(run_cli):
    out = run_cli("--root", "tmp", "download", "--symbol", "AAA", "--timeframe", "D1",
                  "--start", "2026-01-01T00:00:00Z", "--end", "2026-01-05T00:00:00Z")
    assert "ingest" in out
    out = run_cli("--root", "tmp", "update", "--symbol", "AAA", "--timeframe", "D1")
    assert "update" in out


def test_gap_and_missing_and_batch_and_reprocess(run_cli):
    assert "gap2" in run_cli("--root", "tmp", "update-gaps", "--symbol", "AAA", "--timeframe", "D1")
    assert "start" in run_cli("--root", "tmp", "missing", "--symbol", "AAA", "--timeframe", "D1")
    assert "AAA" in run_cli("--root", "tmp", "update-batch", "--symbols", "AAA", "BBB", "--timeframe", "D1")
    assert "reprocess:run-9" in run_cli("--root", "tmp", "reprocess", "--symbol", "AAA",
                                        "--timeframe", "D1", "--run-id", "run-9")


def test_status_coverage_validate_versions(run_cli):
    assert '"timeframe": "D1"' in run_cli("--root", "tmp", "status", "--symbol", "AAA", "--timeframe", "D1")
    assert '"rows": 3' in run_cli("--root", "tmp", "coverage", "--symbol", "AAA", "--timeframe", "D1")
    out = run_cli("--root", "tmp", "validate", "--symbol", "AAA", "--timeframe", "D1")
    assert '"validated_rows": 3' in out and '"validation": "passed"' in out
    assert "v1" in run_cli("--root", "tmp", "versions", "--symbol", "AAA", "--timeframe", "D1")


def test_verify_catalog_and_universe(run_cli):
    assert '"ok": true' in run_cli("--root", "tmp", "verify", "--kind", "catalog")
    out = run_cli("--root", "tmp", "verify", "--kind", "universe")
    assert "AAA-D1" in out and '"venue": "X"' in out


def test_audit_rollback_and_repair_branches(run_cli, monkeypatch):
    _Lake.pending = {"action": "kept"}
    assert "audited" in run_cli("--root", "tmp", "audit", "--symbols", "AAA")
    out = run_cli("--root", "tmp", "rollback", "--symbol", "AAA", "--timeframe", "D1",
                  "--version", "v1", "--reason", "bad")
    assert "rolled back" in out
    # lake 未降级：交给 service.repair_current_lineage
    assert "repaired" in run_cli("--root", "tmp", "repair-current", "--symbol", "AAA", "--timeframe", "D1")
    # lake 判定降级：直接采用 lake 的结论
    _Lake.pending = {"action": "demoted_legacy"}
    assert "demoted_legacy" in run_cli("--root", "tmp", "repair-current", "--symbol", "AAA", "--timeframe", "D1")
    _Lake.pending = {"action": "kept"}


def test_review_actions(run_cli):
    assert "pending" in run_cli("--root", "tmp", "review", "list")
    assert "reopened r1" in run_cli("--root", "tmp", "review", "reopen", "--run-id", "r1")
    assert "approved r1" in run_cli("--root", "tmp", "review", "approve", "--run-id", "r1")
    assert "rejected r1" in run_cli("--root", "tmp", "review", "reject", "--run-id", "r1")
    with pytest.raises(SystemExit):
        run_cli("--root", "tmp", "review", "approve")


def test_holdings_commands(run_cli):
    assert "qqq-ok" in run_cli("--root", "tmp", "qqq-holdings", "--source", "x.csv")
    out = run_cli("--root", "tmp", "holdings", "--fund", "SPY", "--source", "x.csv", "--top", "3")
    assert '"fund": "QQQ"' in out
    out = run_cli("--root", "tmp", "refresh-official-holdings", "--top", "2")
    assert out.count("QQQ") >= 2


def test_sync_universe_default_and_explicit_window(run_cli):
    out = run_cli("--root", "tmp", "sync-universe", "--universe", "qqq-spy-top50")
    assert '"timeframe": "D1"' in out
    out = run_cli("--root", "tmp", "sync-universe", "--universe", "qqq-spy-top50",
                  "--start", "2026-01-01T00:00:00Z", "--end", "2026-02-01T00:00:00Z")
    assert "2026-01-01" in out and "2026-02-01" in out


def test_service_is_built_with_startup_check_by_default(run_cli):
    run_cli("--root", "tmp", "status", "--symbol", "AAA", "--timeframe", "D1")
    assert FakeService.last.startup_check is True
    run_cli("--root", "tmp", "verify", "--kind", "catalog")
    assert FakeService.last.startup_check is False
