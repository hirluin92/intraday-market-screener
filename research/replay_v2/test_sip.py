"""Verifiche locali su risposte inventate. Nessuna comunicazione HTTP."""

import contextlib
import csv
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from research.replay_v2 import sip


def page(body, code=200):
    response = Mock(status_code=code, headers={})
    response.json.return_value = body
    return response


def bar(t, i=0):
    return {"t": t, "o": 100 + i, "h": 102 + i, "l": 99 + i, "c": 101 + i, "v": 10 + i}


def series(opening, n):
    return [
        bar(sip.utc(t), i)
        for i, t in enumerate(pd.date_range(opening, periods=n, freq="min"))
    ]


class TestSIP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "dati"
        self.http = self.enterContext(patch.object(sip.requests, "Session"))
        self.http.return_value.__enter__.return_value = self.session = Mock(headers={})
        self.sleep = self.enterContext(patch.object(sip.time, "sleep"))
        self.enterContext(
            patch.dict(
                os.environ,
                APCA_API_KEY_ID="finto-id",
                APCA_API_SECRET_KEY="finto-segreto",
            )
        )

    def run_cli(
        self,
        responses,
        names="AAPL",
        start="2024-07-03",
        end=None,
        quotes=False,
        flags=(),
    ):
        self.session.get.side_effect = responses
        args = [
            "--start",
            start,
            "--end",
            end or start,
            "--symbols",
            names,
            "--out",
            str(self.out),
        ]
        args.extend(flags)
        if quotes:
            args.append("--quotes")
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            status = sip.main(args)
        self.assertNotIn("finto-", stream.getvalue())
        if status:
            self.assertFalse(self.out.exists(), stream.getvalue())
        return status, stream.getvalue()

    def rows(self, name):
        with (self.out / name).open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_calendar_pagination_and_hashes(self):
        first = series("2024-07-03T13:30:00Z", 210)
        second = series("2024-07-05T13:30:00Z", 390)
        responses = [
            page({"bars": {"AAPL": first[:40]}, "next_page_token": "page-2"}),
            page({"bars": {"AAPL": first[40:], "AMD": first}, "next_page_token": None}),
            page({"bars": {"AAPL": second, "AMD": second}}),
        ]
        status, message = self.run_cli(responses, names="aapl,AMD", end="2024-07-05")
        self.assertEqual(status, 0, message)
        self.assertEqual(self.session.headers["APCA-API-KEY-ID"], "finto-id")
        self.assertEqual(self.session.headers["APCA-API-SECRET-KEY"], "finto-segreto")
        calls = self.session.get.call_args_list
        self.assertEqual(len(calls), 3)  # Il 4 luglio è festivo
        for call in calls:
            self.assertEqual(call.args[0], sip.BASE + "bars")
            self.assertFalse(call.kwargs["allow_redirects"])
            params = call.kwargs["params"]
            self.assertEqual(
                (
                    params["feed"],
                    params["timeframe"],
                    params["adjustment"],
                    params["asof"],
                ),
                ("sip", "1Min", "raw", "-"),
            )
        self.assertEqual(calls[0].kwargs["params"]["end"], "2024-07-03T16:59:00Z")
        self.assertEqual(calls[1].kwargs["params"]["page_token"], "page-2")
        self.assertNotIn("page_token", calls[2].kwargs["params"])
        self.assertEqual(calls[2].kwargs["params"]["end"], "2024-07-05T19:59:00Z")
        rows = self.rows("5m.csv")
        self.assertEqual(len(rows), 240)
        self.assertEqual(list(rows[0]), sip.BAR_HEADER)
        self.assertEqual(
            list(rows[0].values()),
            ["2024-07-03T13:30:00Z", "AAPL", "100", "106", "99", "105", "60"],
        )
        self.assertEqual(len(self.rows("15m.csv")), 80)
        self.assertEqual(len(self.rows("1m.csv")), 1200)
        data = (self.out / "manifest.json").read_text()
        self.assertNotIn("finto-", data)
        manifest = json.loads(data)
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["totals"]["AMD"]["expected_5m"], 120)
        self.assertEqual(manifest["totals"]["AMD"]["coverage_5m_pct"], 100.0)
        for file, digest in manifest["sha256"].items():
            self.assertEqual(
                hashlib.sha256((self.out / file).read_bytes()).hexdigest(), digest
            )

    def test_missing_minute_and_outside(self):
        items = series("2024-07-03T13:29:00Z", 212)
        del items[8]  # 13:37
        status, msg = self.run_cli([page({"bars": {"AAPL": items}})])
        self.assertEqual(status, 1)
        self.assertIn("minuti mancanti", msg)
        status, msg = self.run_cli([], flags=("--allow-gaps",))
        self.assertEqual(
            self.rows("lacune.csv"),
            [{"timestamp": "2024-07-03T13:37:00Z", "symbol": "AAPL"}],
        )
        self.assertEqual(self.session.get.call_count, 1)
        self.assertEqual(status, 0, msg)
        self.assertIn("gaps", msg)
        stats = self.rows("qualita.csv")[0]
        self.assertEqual(
            [stats[k] for k in ("outside_session", "rows_1m", "rows_5m", "rows_15m")],
            ["2", "209", "41", "13"],
        )
        self.assertEqual(stats["first_gap_utc"], "2024-07-03T13:37:00Z")
        self.assertEqual(self.rows("15m.csv")[0]["timestamp"], "2024-07-03T13:45:00Z")
        self.assertEqual(self.rows("5m.csv")[1]["timestamp"], "2024-07-03T13:40:00Z")

    def test_invalid_data_and_pagination(self):
        x = bar("2024-07-03T13:30:00Z")
        for value in (
            dict(x, o=0),
            dict(x, l=104),
            dict(x, v=-1),
            dict(x, c=float("nan")),
            dict(x, t="2024-07-03T13:30:01Z"),
            dict(x, t="2024-07-03T13:30:00"),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    self.run_cli([page({"bars": {"AAPL": [value]}})])[0], 1
                )
        for response in (
            [page({"bars": {"AMD": [x]}})],
            [page({"bars": {}})],
            [page({"bars": {}, "next_page_token": "a"})] * 2,
            [
                page({"bars": {"AAPL": [x]}, "next_page_token": "a"}),
                page({"bars": {"AAPL": [x]}}),
            ],
            [page({"feed": "iex", "bars": {"AAPL": [x]}})],
        ):
            self.assertEqual(self.run_cli(response)[0], 1)

    def test_auth_failures_and_retry(self):
        for code in (301, 401, 403):
            result, msg = self.run_cli([page({"message": "finto-segreto"}, code)])
            self.assertEqual(result, 1)
            self.assertIn(str(code), msg)
        ok = page({"bars": {"AAPL": series("2024-07-03T13:30:00Z", 210)}})
        status, msg = self.run_cli([page({}, 429), ok])
        self.assertEqual(status, 0, msg)
        self.sleep.assert_called_once()
        self.assertEqual(
            json.loads((self.out / "manifest.json").read_text())["retries"], 1
        )

    def test_no_credentials_or_closed_market(self):
        self.assertEqual(self.run_cli([], start="2024-07-04")[0], 1)
        self.assertEqual(self.run_cli([], names="AAPL,aapl")[0], 1)
        with patch.dict(os.environ, APCA_API_KEY_ID=""):
            self.assertEqual(self.run_cli([])[0], 1)
        self.session.get.assert_not_called()

    def test_existing_folder_untouched(self):
        self.out.mkdir()
        (self.out / "preesistente").write_text("prova")
        with contextlib.redirect_stderr(io.StringIO()):
            status = sip.main(
                [
                    "--start",
                    "2024-07-03",
                    "--end",
                    "2024-07-03",
                    "--symbols",
                    "AAPL",
                    "--out",
                    str(self.out),
                ]
            )
        self.assertEqual(status, 1)
        self.assertEqual((self.out / "preesistente").read_text(), "prova")
        self.session.get.assert_not_called()

    def test_dst(self):
        periods = sip.sessions("2024-03-08", "2024-03-11", False)
        self.assertEqual(
            [sip.utc(a) for a, _ in periods],
            ["2024-03-08T14:30:00Z", "2024-03-11T13:30:00Z"],
        )

    def test_quotes_window_flags_and_nanoseconds(self):
        q = {
            "t": "2024-07-03T16:59:00.000000123Z",
            "bp": 100,
            "ap": 101,
            "bs": 5,
            "as": 7,
        }
        data = [
            page({"quotes": {"AAPL": [q]}, "next_page_token": "next"}),
            page({"quotes": {"AAPL": [q, dict(q, bp=102), dict(q, ap=103)]}}),
        ]
        start, end = "2024-07-03T16:59:00Z", "2024-07-03T17:00:00Z"
        status, msg = self.run_cli(data, start=start, end=end, quotes=True)
        self.assertEqual(status, 0, msg)
        call = self.session.get.call_args
        self.assertEqual(call.args[0], sip.BASE + "quotes")
        self.assertNotIn("adjustment", call.kwargs["params"])
        self.assertEqual(call.kwargs["params"]["end"], "2024-07-03T16:59:59.999999999Z")
        stats = self.rows("qualita.csv")[0]
        self.assertEqual(
            (stats["duplicates"], stats["valid"], stats["invalid"]), ("1", "2", "1")
        )
        out = self.rows("quotes.csv")
        self.assertEqual(out[0]["timestamp"], q["t"])
        self.assertEqual([r["valid"] for r in out], ["1", "0", "1"])

    def test_quotes_reject_outside_and_oversize(self):
        for start, end in [("16:59", "17:01"), ("16:30", "16:46"), ("16:00", "16:00")]:
            code, _ = self.run_cli(
                [],
                start="2024-07-03T" + start + ":00Z",
                end="2024-07-03T" + end + ":00Z",
                quotes=True,
            )
            self.assertEqual(code, 1)
        self.session.get.assert_not_called()

    def test_interrupted_month_then_cache_hit(self):
        def day(d):
            return page({"bars": {"AAPL": series(f"2024-{d}T14:30:00Z", 390)}})

        span = {"start": "2024-01-31", "end": "2024-02-01"}
        result, msg = self.run_cli([day("01-31"), page({}, 429), page({}, 403)], **span)
        self.assertEqual(result, 1)
        self.assertIn("403", msg)
        self.assertEqual(len(list((self.out.parent / ".sip-cache").iterdir())), 1)
        self.session.get.reset_mock()
        result, msg = self.run_cli([day("02-01")], **span)
        self.assertEqual(result, 0, msg)
        self.assertEqual(self.session.get.call_count, 1)
        self.assertIn(
            "2024-02-01", self.session.get.call_args.kwargs["params"]["start"]
        )
        self.assertEqual(len(self.rows("1m.csv")), 780)
        self.assertEqual(len(self.rows("5m.csv")), 156)
        self.assertEqual(len(self.rows("15m.csv")), 52)
        self.assertEqual(len(self.rows("lacune.csv")), 0)
        manifest = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual([x["cache_hit"] for x in manifest["chunks"]], [True, False])
        first = self.out
        self.out = first.parent / "again"
        with patch.dict(os.environ, APCA_API_KEY_ID=""):
            result, msg = self.run_cli([], **span)
        self.assertEqual(result, 0, msg)
        self.assertEqual(
            (self.out / "1m.csv").read_bytes(), (first / "1m.csv").read_bytes()
        )
        self.assertEqual(self.session.get.call_count, 1)

    def test_bad_cache_digest_fails_closed(self):
        first = page({"bars": {"AAPL": series("2024-07-03T13:30:00Z", 210)}})
        self.assertEqual(self.run_cli([first])[0], 0)
        folder = next((self.out.parent / ".sip-cache").iterdir())
        (folder / "1m.csv").write_bytes(b"overwritten")
        self.out = self.out.parent / "again"
        result, msg = self.run_cli([])
        self.assertEqual(result, 1)
        self.assertIn("modificato", msg)
        self.assertEqual(self.session.get.call_count, 1)

    def test_cache_keys_include_tickers(self):
        first = series("2024-07-03T13:30:00Z", 210)
        self.assertEqual(self.run_cli([page({"bars": {"AAPL": first}})])[0], 0)
        self.out = self.out.parent / "again"
        self.assertEqual(
            self.run_cli([page({"bars": {"AMD": first}})], names="AMD")[0], 0
        )
        self.assertEqual(self.session.get.call_count, 2)
        self.assertEqual(self.rows("1m.csv")[0]["symbol"], "AMD")

    def test_prompt_no_plaintext_fallback(self):
        with (
            patch.dict(os.environ, APCA_API_KEY_ID="", APCA_API_SECRET_KEY=""),
            patch.object(sip.sys.stdin, "isatty", return_value=False),
        ):
            self.assertEqual(self.run_cli([], flags=("--prompt",))[0], 1)
        with (
            patch.dict(os.environ, APCA_API_KEY_ID="", APCA_API_SECRET_KEY=""),
            patch.object(sip.sys.stdin, "isatty", return_value=True),
            patch.object(
                sip.getpass, "getpass", side_effect=["finto-uno", "finto-due"]
            ),
        ):
            first = series("2024-07-03T13:30:00Z", 210)
            self.assertEqual(
                self.run_cli([page({"bars": {"AAPL": first}})], flags=("--prompt",))[0],
                0,
            )
        self.assertEqual(self.session.headers["APCA-API-SECRET-KEY"], "finto-due")
        for f in self.out.parent.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"finto-", f.read_bytes())

    def test_cache_totals_cannot_override_gaps(self):
        first = series("2024-07-03T13:30:00Z", 208)
        self.assertEqual(self.run_cli([page({"bars": {"AAPL": first}})])[0], 1)
        folder = next((self.out.parent / ".sip-cache").iterdir())
        p = folder / "manifest.json"
        doc = json.loads(p.read_text())
        doc["totals"]["AAPL"]["missing_1m"] = 0
        p.write_text(json.dumps(doc))
        result, msg = self.run_cli([])
        self.assertEqual(result, 1)
        self.assertIn("incoerenti", msg)

    def test_forbid_writing_inside_checkout(self):
        with contextlib.redirect_stderr(io.StringIO()):
            status = sip.main(
                [
                    "--start",
                    "2024-07-03",
                    "--end",
                    "2024-07-03",
                    "--symbols",
                    "AAPL",
                    "--out",
                    str(Path(sip.__file__).parent / "dati_raw"),
                ]
            )
        self.assertEqual(status, 1)
        self.session.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
