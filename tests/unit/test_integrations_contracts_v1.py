"""集成层（OKX / MT5）契约测试：全部用假客户端，不联网、不连终端。

目的：把 cli 与 integrations 两个包的覆盖缺口补上，且证明"守卫逻辑"本身正确
（未授权时拒绝下单、杠杆上限、缺凭据时的报错文案、MT5 失败路径）。
"""

from __future__ import annotations

import sys
import types
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from inv_trend.adapters.integrations import okx as okx_mod
from inv_trend.adapters.integrations import mt5 as mt5_mod


# --------------------------------------------------------------------------- #
# OKX：配置与守卫
# --------------------------------------------------------------------------- #


def test_config_rejects_leverage_above_the_internal_cap() -> None:
    with pytest.raises(ValueError, match="leverage limit is 3"):
        okx_mod.OKXConfig(default_swap_leverage=4, max_leverage=4)


def test_config_flag_tracks_simulation_mode() -> None:
    assert okx_mod.OKXConfig(simulated=True).flag == "1"
    assert okx_mod.OKXConfig(simulated=False).flag == "0"


def test_require_credentials_lists_every_missing_name() -> None:
    config = okx_mod.OKXConfig(api_key="k")
    with pytest.raises(RuntimeError) as excinfo:
        config.require_credentials()

    message = str(excinfo.value)
    assert "OKX_SECRET_KEY" in message and "OKX_PASSPHRASE" in message
    assert "OKX_API_KEY" not in message
    okx_mod.OKXConfig(api_key="k", secret_key="s", passphrase="p").require_credentials()


def test_from_env_reads_flags_and_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKX_SIMULATED", "0")
    monkeypatch.setenv("OKX_ENABLE_TRADING", "yes")
    monkeypatch.setenv("OKX_PROXY", " ")
    monkeypatch.delenv("OKX_DOMAIN", raising=False)

    config = okx_mod.OKXConfig.from_env(env_file=None)

    assert config.simulated is False
    assert config.enable_trading is True
    assert config.proxy is None
    assert config.domain == "https://www.okx.com"


def test_env_bool_treats_unset_as_default_and_junk_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOME_FLAG", raising=False)
    assert okx_mod._env_bool("SOME_FLAG", default=True) is True
    monkeypatch.setenv("SOME_FLAG", " maybe ")
    assert okx_mod._env_bool("SOME_FLAG", default=True) is False


def test_number_to_str_keeps_integers_and_decimals_exact() -> None:
    assert okx_mod._number_to_str("1.50") == "1.50"
    assert okx_mod._number_to_str(Decimal("2.000")) == "2.000"
    assert okx_mod._number_to_str(0.1) == "0.1"


def test_clean_params_drops_empty_values_only() -> None:
    assert okx_mod._clean_params({"a": "1", "b": "", "c": "0"}) == {"a": "1", "c": "0"}


def test_ensure_okx_success_raises_with_code_and_data() -> None:
    assert okx_mod._ensure_okx_success({"code": "0", "data": []})["code"] == "0"
    with pytest.raises(RuntimeError, match="50111"):
        okx_mod._ensure_okx_success({"code": "50111", "msg": "bad", "data": [{"sCode": "1"}]})


def test_data_rejects_unexpected_payload() -> None:
    with pytest.raises(RuntimeError, match="unexpected OKX data payload"):
        okx_mod._data({"code": "0", "data": {"not": "a list"}})


# --------------------------------------------------------------------------- #
# OKX：客户端行为（假 SDK）
# --------------------------------------------------------------------------- #


class _FakeMarket:
    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.ticker_rows: list[dict[str, object]] = [{"instId": "BTC-USDT-SWAP", "last": "1"}]

    def get_ticker(self, **kwargs: object) -> dict[str, object]:
        return {"code": "0", "data": self.ticker_rows}

    def get_candlesticks(self, **kwargs: object) -> dict[str, object]:
        return {"code": "0", "data": [["1700000000000", "1", "2", "0.5", "1.5", "10", "1", "2", "1"]]}

    def get_history_candlesticks(self, **kwargs: object) -> dict[str, object]:
        return self.get_candlesticks(**kwargs)


class _FakePublic:
    def __init__(self, **kwargs: object) -> None:
        pass

    def get_system_time(self) -> dict[str, object]:
        return {"code": "0", "data": [{"ts": "1"}]}

    def get_instruments(self, **kwargs: object) -> dict[str, object]:
        return {"code": "0", "data": [{"instId": "BTC-USDT-SWAP"}]}


class _FakeAccount:
    calls: list[tuple[str, dict[str, object]]] = []

    def __init__(self, **kwargs: object) -> None:
        pass

    def get_account_balance(self, **kwargs: object) -> dict[str, object]:
        return {"code": "0", "data": [{"totalEq": "1"}]}

    def get_positions(self, **kwargs: object) -> dict[str, object]:
        return {"code": "0", "data": []}

    def set_leverage(self, **kwargs: object) -> dict[str, object]:
        _FakeAccount.calls.append(("set_leverage", dict(kwargs)))
        return {"code": "0", "data": []}


class _FakeTrade:
    calls: list[tuple[str, dict[str, object]]] = []

    def __init__(self, **kwargs: object) -> None:
        pass

    def place_order(self, **kwargs: object) -> dict[str, object]:
        _FakeTrade.calls.append(("place_order", dict(kwargs)))
        return {"code": "0", "data": [{"ordId": "1"}]}

    def cancel_order(self, **kwargs: object) -> dict[str, object]:
        _FakeTrade.calls.append(("cancel_order", dict(kwargs)))
        return {"code": "0", "data": [{"ordId": "1"}]}


@pytest.fixture()
def fake_client(monkeypatch: pytest.MonkeyPatch) -> okx_mod.OKXClient:
    monkeypatch.setattr(okx_mod, "MarketAPI", _FakeMarket)
    monkeypatch.setattr(okx_mod, "PublicAPI", _FakePublic)
    monkeypatch.setattr(okx_mod, "AccountAPI", _FakeAccount)
    monkeypatch.setattr(okx_mod, "TradeAPI", _FakeTrade)
    _FakeAccount.calls.clear()
    _FakeTrade.calls.clear()
    return okx_mod.OKXClient(okx_mod.OKXConfig())


def test_market_reads_work_without_credentials(fake_client: okx_mod.OKXClient) -> None:
    assert fake_client.system_time()["data"][0]["ts"] == "1"
    assert fake_client.instruments()[0]["instId"] == "BTC-USDT-SWAP"
    assert fake_client.ticker()["last"] == "1"


def test_ticker_raises_when_provider_returns_nothing(fake_client: okx_mod.OKXClient) -> None:
    fake_client.market.ticker_rows = []
    with pytest.raises(RuntimeError, match="no ticker data"):
        fake_client.ticker()


def test_candles_build_a_frame(fake_client: okx_mod.OKXClient) -> None:
    frame = fake_client.candles("BTC-USDT-SWAP", bar="1D", limit=1)

    assert "close" in frame.columns
    assert frame["source"].iloc[0] == "okx"


def test_account_reads_require_credentials(fake_client: okx_mod.OKXClient) -> None:
    with pytest.raises(RuntimeError, match="missing OKX private API credentials"):
        fake_client.balance()


def test_trading_guards_refuse_before_any_exchange_call(fake_client: okx_mod.OKXClient) -> None:
    with pytest.raises(RuntimeError, match="missing OKX private API credentials"):
        fake_client.place_order("BTC-USDT-SWAP", "buy", 1, "market", dry_run=False)
    assert _FakeTrade.calls == []


def test_dry_run_returns_the_would_submit_payload(fake_client: okx_mod.OKXClient) -> None:
    result = fake_client.place_market_order("BTC-USDT-SWAP", "buy", Decimal("1.5"))

    assert result["dry_run"] is True
    assert result["would_submit"]["sz"] == "1.5"
    assert "px" not in result["would_submit"]
    assert _FakeTrade.calls == []


def test_enabled_trading_submits_and_cancels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(okx_mod, "MarketAPI", _FakeMarket)
    monkeypatch.setattr(okx_mod, "PublicAPI", _FakePublic)
    monkeypatch.setattr(okx_mod, "AccountAPI", _FakeAccount)
    monkeypatch.setattr(okx_mod, "TradeAPI", _FakeTrade)
    _FakeTrade.calls.clear()
    client = okx_mod.OKXClient(
        okx_mod.OKXConfig(api_key="k", secret_key="s", passphrase="p", enable_trading=True)
    )

    placed = client.place_limit_order("BTC-USDT-SWAP", "sell", 2, Decimal("10"), dry_run=False)
    cancelled = client.cancel_order("BTC-USDT-SWAP", order_id="1")

    assert placed["data"][0]["ordId"] == "1"
    assert cancelled["data"][0]["ordId"] == "1"
    assert [name for name, _ in _FakeTrade.calls] == ["place_order", "cancel_order"]


def test_set_leverage_rejects_values_above_the_cap(fake_client: okx_mod.OKXClient) -> None:
    with pytest.raises(RuntimeError, match="missing OKX private API credentials"):
        fake_client.set_leverage("BTC-USDT-SWAP", 3)

    client = okx_mod.OKXClient(
        okx_mod.OKXConfig(api_key="k", secret_key="s", passphrase="p", enable_trading=True)
    )
    with pytest.raises(ValueError, match="exceeds configured max"):
        client.set_leverage("BTC-USDT-SWAP", 4)
    assert client.set_leverage("BTC-USDT-SWAP", 2)["code"] == "0"


def test_cancel_order_requires_an_identifier() -> None:
    client = okx_mod.OKXClient(
        okx_mod.OKXConfig(api_key="k", secret_key="s", passphrase="p", enable_trading=True)
    )
    with pytest.raises(ValueError, match="order_id or client_order_id"):
        client.cancel_order("BTC-USDT-SWAP")


def test_candles_to_frame_parses_rows_and_handles_empty() -> None:
    rows = [["1700000000000", "1", "2", "0.5", "1.5", "10", "1", "2", "1"]]
    frame = okx_mod.okx_candles_to_frame(rows, "BTC-USDT-SWAP", "1D")

    assert frame["close"].iloc[0] == 1.5
    assert frame["symbol"].iloc[0] == "BTC-USDT-SWAP"
    empty = okx_mod.okx_candles_to_frame([], "BTC-USDT-SWAP", "1D")
    assert empty.empty and "time" in empty.columns


# --------------------------------------------------------------------------- #
# MT5：假终端
# --------------------------------------------------------------------------- #


class _FakeMt5(types.ModuleType):
    TIMEFRAME_D1 = 16408
    TIMEFRAME_H1 = 16385

    def __init__(self) -> None:
        super().__init__("MetaTrader5")
        self.initialized = False
        self.shutdown_called = False
        self.rates = [{"time": 1700000000, "open": 1.0, "high": 2.0, "low": 0.5,
                       "close": 1.5, "tick_volume": 10, "spread": 1}]
        self.symbol_ok = True
        self.symbols = [types.SimpleNamespace(name="BTCUSD"), types.SimpleNamespace(name="ETHUSD")]
        self.info = types.SimpleNamespace(trade_contract_size=1.0, volume_step=0.01, volume_min=0.01)
        self.init_result = True

    def initialize(self, **kwargs: object) -> bool:
        self.initialized = True
        return self.init_result

    def shutdown(self) -> None:
        self.shutdown_called = True

    def last_error(self) -> tuple[int, str]:
        return (-1, "boom")

    def symbol_select(self, symbol: str, enable: bool) -> bool:
        return self.symbol_ok

    def symbols_get(self, pattern: str) -> list[object] | None:
        return self.symbols

    def symbol_info(self, symbol: str) -> object | None:
        return self.info

    def copy_rates_range(self, *args: object) -> list[dict[str, float]]:
        return self.rates

    def copy_rates_from_pos(self, *args: object) -> list[dict[str, float]]:
        return self.rates


@pytest.fixture()
def fake_mt5(monkeypatch: pytest.MonkeyPatch) -> _FakeMt5:
    module = _FakeMt5()
    monkeypatch.setitem(sys.modules, "MetaTrader5", module)
    return module


def test_mt5_timeframe_maps_names_and_rejects_unknown(fake_mt5: _FakeMt5) -> None:
    assert mt5_mod.mt5_timeframe("d1") == 16408
    with pytest.raises(ValueError, match="unsupported timeframe"):
        mt5_mod.mt5_timeframe("X9")


def test_mt5_session_initialises_and_shuts_down(fake_mt5: _FakeMt5) -> None:
    with mt5_mod.mt5_session(path="C:/terminal64.exe") as session:
        assert session is fake_mt5
    assert fake_mt5.initialized and fake_mt5.shutdown_called


def test_mt5_session_reports_initialise_failure(fake_mt5: _FakeMt5) -> None:
    fake_mt5.init_result = False
    with pytest.raises(RuntimeError, match="mt5.initialize failed"):
        with mt5_mod.mt5_session():
            pass


def test_fetch_ohlc_returns_a_float_frame(fake_mt5: _FakeMt5) -> None:
    frame = mt5_mod.fetch_mt5_ohlc("BTCUSD", "D1", count=1)

    assert list(frame.columns) == ["open", "high", "low", "close", "volume", "spread"]
    assert frame["close"].iloc[0] == 1.5
    assert str(frame.index.tz) == "UTC"


def test_fetch_ohlc_range_and_validation_paths(fake_mt5: _FakeMt5) -> None:
    start = datetime(2024, 1, 1)
    frame = mt5_mod.fetch_mt5_ohlc("BTCUSD", "H1", start, "2024-01-02")
    assert not frame.empty

    with pytest.raises(ValueError, match="count must be positive"):
        mt5_mod.fetch_mt5_ohlc("BTCUSD", "D1", count=0)

    fake_mt5.symbol_ok = False
    with pytest.raises(RuntimeError, match="cannot select MT5 symbol"):
        mt5_mod.fetch_mt5_ohlc("BTCUSD", "D1", count=1)

    fake_mt5.symbol_ok = True
    fake_mt5.rates = []
    with pytest.raises(RuntimeError, match="no MT5 rates"):
        mt5_mod.fetch_mt5_ohlc("BTCUSD", "D1", count=1)


def test_fetch_many_and_list_symbols(fake_mt5: _FakeMt5) -> None:
    many = mt5_mod.fetch_mt5_ohlc_many(["BTCUSD", "ETHUSD"], "D1", count=1)
    assert sorted(many) == ["BTCUSD", "ETHUSD"]

    assert mt5_mod.list_mt5_symbols(limit=1) == ["BTCUSD"]

    fake_mt5.symbols = None  # type: ignore[assignment]
    with pytest.raises(RuntimeError, match="cannot list MT5 symbols"):
        mt5_mod.list_mt5_symbols()


def test_build_asset_specs_uses_terminal_metadata(fake_mt5: _FakeMt5) -> None:
    specs = mt5_mod.build_mt5_asset_specs(["BTCUSD"], {"BTCUSD": {"cost_bps": 7.0}})

    spec = specs["BTCUSD"]
    assert spec.qty_step == pytest.approx(0.01)
    assert spec.cost_bps == pytest.approx(7.0)

    fake_mt5.symbol_ok = False
    with pytest.raises(RuntimeError, match="cannot select MT5 symbol"):
        mt5_mod.build_mt5_asset_specs(["BTCUSD"])

    fake_mt5.symbol_ok = True
    fake_mt5.info = None
    with pytest.raises(RuntimeError, match="cannot read MT5 symbol info"):
        mt5_mod.build_mt5_asset_specs(["BTCUSD"])


def test_to_utc_datetime_normalises_naive_and_string_inputs() -> None:
    naive = mt5_mod._to_utc_datetime(datetime(2024, 1, 1))
    from_string = mt5_mod._to_utc_datetime("2024-01-01T00:00:00")

    assert naive.tzinfo is timezone.utc
    assert from_string.tzinfo is not None
