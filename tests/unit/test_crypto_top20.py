"""Dynamic crypto top-N ranking: exclusions and stable ordering."""

from __future__ import annotations

from inv_trend.data.okx_trafi import OkxTrafiClient, crypto_asset_kind, fetch_crypto_top


class Transport:
    def __init__(self, payload):
        self.payload = payload

    def __call__(self, url, params):
        return 200, self.payload


def _client(payload):
    return OkxTrafiClient(transport=Transport(payload), jitter=lambda: 0.0)


def _coins():
    symbols = ["BTC", "ETH", "USDT", "BNB", "WBTC", "SOL", "USDC", "XRP", "STETH",
               "DOGE", "ADA", "TRX", "LINK", "AVAX", "XLM", "SUI", "LTC", "HBAR",
               "BCH", "TON", "DOT", "UNI", "AAVE", "NEAR", "APT"]
    return [{"symbol": symbol, "name": symbol, "market_cap_rank": index + 1,
             "market_cap": 1_000_000 - index} for index, symbol in enumerate(symbols)]


def test_crypto_top20_excludes_stable_and_wrapped_and_keeps_rank():
    excluded: list[dict] = []
    picked, gap = fetch_crypto_top(
        _client(_coins()), limit=20, excluded=excluded)
    assert gap is None
    assert len(picked) == 20
    assert [item["symbol"] for item in picked][:3] == ["BTC", "ETH", "BNB"]
    assert all(crypto_asset_kind(item["symbol"]) == "coin" for item in picked)
    kinds = {item["symbol"]: item["kind"] for item in excluded}
    assert kinds == {"USDT": "stablecoin", "WBTC": "wrapped", "USDC": "stablecoin",
                     "STETH": "wrapped"}
    assert [item["market_cap_rank"] for item in picked] == sorted(
        item["market_cap_rank"] for item in picked)


def test_crypto_asset_kind_classifies_tokenized_fund():
    assert crypto_asset_kind("FIGR_HELOC") == "tokenized_fund"
    assert crypto_asset_kind("wbtc") == "wrapped"
    assert crypto_asset_kind("BTC") == "coin"
    assert crypto_asset_kind(None) == "coin"
