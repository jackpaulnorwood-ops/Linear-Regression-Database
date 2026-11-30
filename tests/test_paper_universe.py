import unittest
from types import SimpleNamespace

from paper_universe import eligible_asset_symbols


def make_asset(symbol, name, exchange="NASDAQ", tradable=True):
    return SimpleNamespace(
        symbol=symbol,
        name=name,
        exchange=exchange,
        tradable=tradable,
        asset_class="us_equity",
    )


class PaperUniverseTests(unittest.TestCase):
    def test_filters_exchange_product_name_price_liquidity_and_history(self):
        assets = [
            make_asset("AAPL", "Apple Inc."),
            make_asset("SPY", "SPDR S&P 500 ETF Trust"),
            make_asset("OTC", "Example Inc.", exchange="OTC"),
            make_asset("HALT", "Halt Inc.", tradable=False),
            make_asset("CHEAP", "Cheap Inc."),
            make_asset("ILLIQ", "Illiquid Inc."),
            make_asset("NEW", "New Listing Inc."),
        ]
        metrics = {
            "AAPL": (230.0, 20_000_000.0, 20),
            "SPY": (600.0, 50_000_000.0, 20),
            "OTC": (10.0, 50_000_000.0, 20),
            "HALT": (10.0, 50_000_000.0, 20),
            "CHEAP": (4.99, 50_000_000.0, 20),
            "ILLIQ": (10.0, 9_999_999.0, 20),
            "NEW": (10.0, 50_000_000.0, 14),
        }

        self.assertEqual(eligible_asset_symbols(assets, metrics), ["AAPL"])


if __name__ == "__main__":
    unittest.main()