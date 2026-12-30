"""Offline tests. Transport and database boundaries are replaced locally."""
from contextlib import nullcontext
import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import httpx
from fastapi.testclient import TestClient

import configure
from atlas import api, market, subscriptions as sub


class Catalog(unittest.TestCase):
    def test_fixture(self):
        for symbol in market.SYMBOLS:
            frames = dict(market.fixture_frames(symbol, 1800000020000))
            self.assertEqual(set(frames), set(market.CHANNELS))
            for name, rows in frames.items():
                for raw in rows:
                    market.normalize(name, raw)

    def test_exchange(self):
        row = dict(symbol="TESTUSDT", status="TRADING", contractType="PERPETUAL",
                   marginAsset="USDT", quoteAsset="USDT", baseAsset="TEST")
        self.assertEqual(configure.checked("TESTUSDT", {"symbols": [row]})["name"], "TEST")
        for key, value in [("status", "HALT"), ("contractType", "DELIVERY"),
                           ("quoteAsset", "USD"), ("marginAsset", "USD")]:
            with self.assertRaises(ValueError):
                configure.checked("TESTUSDT", {"symbols": [{**row, key: value}]})

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "frontend").mkdir()
            (root / "backend/atlas").mkdir(parents=True)
            (root / "backend/atlas/demo.json").write_text('{"DEMOUSDT": {}}')
            local = root / "local"
            def info(*args, **kwargs):
                rows = [dict(symbol=k+"USDT", status="TRADING", contractType="PERPETUAL",
                             marginAsset="USDT", quoteAsset="USDT", baseAsset=k) for k in ("RED","BLUE")]
                return io.BytesIO(json.dumps({"symbols": rows}).encode())
            with patch.multiple(configure, ROOT=root, LOCAL=local), patch("urllib.request.urlopen", info):
                configure.prepare("add", "redusdt")
                configure.prepare("add", "BLUEUSDT")
                configure.prepare("remove", "REDUSDT")
                configure.prepare("demo")
                self.assertNotIn("BLUE", (local/"fixture.json").read_text())
                configure.prepare("live")
                self.assertEqual(list(json.loads((local/"binance.json").read_text())), ["BLUEUSDT"])
                self.assertEqual((local/"binance.json").read_bytes(), (root/"frontend/instruments.json").read_bytes())
                self.assertEqual(local.stat().st_mode & 0o777, 0o700)


class Routes(unittest.TestCase):
    def setUp(self):
        api.app.state.http_counts = {}
        self.client = TestClient(api.app, base_url="http://localhost")
        self.origin = {"Origin": "http://localhost"}

    def test_reject_foreign_and_invalid(self):
        for path in ("/api/v1/subscriptions/news/fed", "/api/v1/social/accounts"):
            r = self.client.put(path, headers={"Origin": "https://example.org"}, json={"handle":"demo"})
            self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.put("/api/v1/subscriptions/news/other", headers=self.origin).status_code, 422)
        self.assertEqual(self.client.put("/api/v1/social/accounts", headers=self.origin,
                                         json={"handle":"bad name"}).status_code, 422)

    def test_news(self):
        enabled = set()
        def execute(sql, args=()):
            if sql.startswith("INSERT"):
                enabled.add(args[0])
            if sql.startswith("DELETE"):
                enabled.discard(args[0])
            return [{"provider": key} for key in enabled]
        db = MagicMock()
        db.execute.side_effect = execute
        with patch.object(sub, "connect", lambda: nullcontext(db)):
            path = "/api/v1/subscriptions/news"
            for _ in range(2):
                self.assertTrue(self.client.put(path+"/fed", headers=self.origin).json()["ok"])
            self.assertEqual(self.client.get(path).json()["enabled"], ["fed"])
            self.client.delete(path+"/fed", headers=self.origin)
            self.assertEqual(self.client.get(path).json()["enabled"], [])

    def test_accounts(self):
        db = MagicMock()
        db.execute.return_value.rowcount = 1
        with patch.object(api, "connect", lambda: nullcontext(db)):
            path = "/api/v1/social/accounts"
            self.assertEqual(self.client.put(path, headers=self.origin, json={"handle":"Demo"}).status_code, 200)
            self.assertEqual(db.execute.call_args_list[0].args[1][0], "demo")
            self.assertEqual(self.client.delete(path+"/demo", headers=self.origin).status_code, 200)

    def test_x_transport(self):
        def reply(req):
            self.assertEqual(req.url.host, "api.x.com")
            self.assertEqual(req.headers["Authorization"], "Bearer dummy")
            self.assertIn("from:demo", req.url.params["query"])
            item = dict(id="42", text="synthetic", author_id="1", created_at="2026-01-01T00:00:00Z")
            return httpx.Response(200, json={"data":[item, {**item,"author_id":"2"}],
                "includes":{"users":[{"id":"1","username":"demo"},{"id":"2","username":"other"}]}})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
                await sub.recent(client, "dummy", {"demo"})
        with patch.object(sub.x_stream, "persist") as store:
            asyncio.run(run())
            store.assert_called_once()
            self.assertFalse(store.call_args.kwargs["deliver"])
