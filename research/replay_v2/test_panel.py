"""Verifiche locali del confronto con casi artificiali. Nessun accesso di rete."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from . import panel as r


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Cases(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = "2026-03-16"
        self.b = "2026-04-30"
        self.cal = r.c.cal.get_calendar("NYSE").schedule(self.a, self.b)

    def simulate(self, kind="normal"):
        for sym in ["SPY", "AAPL"]:
            with (self.root / f"{sym}.csv").open("w", newline="") as f:
                out = csv.writer(f)
                out.writerow(
                    [
                        "timestamp",
                        "symbol",
                        "open",
                        "high",
                        "low",
                        "close",
                        "volume",
                        "trade_count",
                        "vwap",
                    ]
                )
                for i, t in enumerate(self.cal.market_open):
                    for j in range(106):
                        if sym == "SPY" and (i, j) in (
                            (0, 0),
                            (1, 40),
                            (len(self.cal) - 1, 70),
                        ):
                            continue
                        value = 2000 if sym == "AAPL" else 100
                        sale = 100.25 if i % 2 else 99.89
                        if kind == "new" and i >= len(self.cal) * 4 // 5:
                            sale = 99.79
                        if sym == "SPY" and j == 105:
                            value = sale
                        stamp = (t + j * r.e.MINUTE).strftime("%Y-%m-%dT%H:%M:%SZ")
                        out.writerow(
                            [
                                stamp,
                                sym,
                                value,
                                value + 0.07,
                                value - 0.08,
                                value + 0.06,
                                50,
                                5,
                                value,
                            ]
                        )

    def test_baseline_and_gaps(self):
        self.simulate()
        root = self.root
        r.run(root, root / "out", ("SPY", "AAPL"), self.a, self.b)
        reference = r.c.run(
            root / "SPY.csv", "SPY", root / "ref", first=self.a, last=self.b
        )
        summary = read(root / "out/SPY/summary.json")
        for field in [
            "winner",
            "active_comparator",
            "development",
            "selection",
            "excluded",
        ]:
            self.assertEqual(reference[field], summary[field])
        for costs in ["base", "stress"]:
            self.assertEqual(reference["final"][costs], summary["final"][costs])
        separate = read(root / "out/external.json")[0]
        self.assertEqual(separate["active"], "positive")
        self.assertEqual(separate["excluded"], 3)
        self.assertEqual(separate["sessions"], len(self.cal) - 3)
        self.assertEqual(separate["trades"], separate["sessions"])
        self.assertAlmostEqual(
            separate["before_fees"] - separate["fees"], separate["net"], 5
        )
        # Nove azioni a 100 USD, vendita a prezzi diversi secondo la seduta.
        exits = [100.25 if i % 2 else 99.89 for i in range(2, len(self.cal) - 1)]
        self.assertEqual(len(exits), separate["trades"])
        self.assertAlmostEqual(
            separate["same_fills_gross"], 9 * sum(x - 100 for x in exits), 6
        )
        self.assertAlmostEqual(
            separate["price_penalty"], 9 * sum(100 + x for x in exits) / 10000, 6
        )
        self.assertEqual(separate["orders"], len(exits) * 2)
        self.assertGreater(separate["zero_net"], separate["net"])
        apple = read(root / "out/AAPL/summary.json")
        self.assertEqual(apple["winner"], "cash")
        self.assertEqual(apple["final"]["base"]["daily"]["trades"], 0)
        self.assertEqual(
            apple["final"]["base"]["daily"]["statuses"],
            {"budget": len(self.cal) - len(self.cal) * 4 // 5},
        )

    def test_no_selection_leakage(self):
        for kind in ["normal", "new"]:
            self.simulate(kind)
            r.run(self.root, self.root / kind, ("SPY",), self.a, self.b)
        a, b = [read(self.root / k / "SPY/summary.json") for k in ("normal", "new")]
        for field in ["winner", "active_comparator", "development", "selection"]:
            self.assertEqual(a[field], b[field])
        self.assertNotEqual(
            a["final"]["base"]["daily"]["net_usd"],
            b["final"]["base"]["daily"]["net_usd"],
        )
        self.assertNotIn("final", read(self.root / "normal/SPY/selection.json"))

    def test_source_overlap_and_invalid_list(self):
        with self.assertRaises(ValueError):
            r.protocol("2026-03-01", self.b, "2026-03-13")
        with self.assertRaises(ValueError):
            r.run(self.root, self.root / "z", ("SPY", "SPY"), self.a, self.b)


if __name__ == "__main__":
    unittest.main()
