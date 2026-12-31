"""Checks openapi.yaml against the reference server (pacabot-core, installed alongside): every path is a route
there with the same methods, and real answers (from a fake paper account) validate against the spec: required
fields, types and nulls."""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import pytest
import yaml
from openapi_schema_validator import OAS31Validator
from openapi_spec_validator import validate

from pacabot_core import config, lease, pairing
from pacabot_core.paths import ACCOUNTS_DIR
from pacabot_core.web import app as web

SPEC_PATH = os.path.join(os.path.dirname(__file__), "..", "openapi.yaml")
GUIDE_PATH = os.path.join(os.path.dirname(__file__), "..", "compatible-server.md")
LOCAL = {"REMOTE_ADDR": "127.0.0.1"}
ACCOUNT = "t-spec"
SNAP = {"number": "PA000", "status": "ACTIVE", "equity": 100.0, "cash": 50.0, "invested": 50.0, "broker_equity": 98.0, "day_change": 1.0,
        "day_change_pct": 1.0, "market_open": False, "next_open": "2026-12-18T09:30:00-05:00",
        "next_close": "2026-12-18T16:00:00-05:00"}


def fake(monkeypatch, name, value):
    """Replaces a name in every module of the server's web package that has it, so it doesn't matter which one that is."""
    modules = [m for path, m in list(sys.modules.items()) if path.startswith("pacabot_core.web.")]
    found = [(m, n) for m in modules for n in (name, f"_{name}") if hasattr(m, n)]
    assert found, f"the server has no {name}"
    for module, n in found:
        monkeypatch.setattr(module, n, value)


@pytest.fixture(scope="module")
def spec():
    with open(SPEC_PATH) as f:
        return yaml.safe_load(f)


@pytest.fixture
def client(monkeypatch):
    """One paper account owned by the test user, with the broker faked out."""
    d = os.path.join(ACCOUNTS_DIR, ACCOUNT)
    os.makedirs(os.path.join(d, "logs"), exist_ok=True)
    with open(os.path.join(d, "account.env"), "w") as f:
        f.write("ALPACA_API_KEY=PKTEST\nALPACA_SECRET_KEY=x\nALPACA_PAPER=true\n")
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump({"name": "Paper", "owner": "test@example.com", "viewers": []}, f)

    class Trading:
        def get_all_positions(self):
            return []

    fake(monkeypatch, "account_snapshot", lambda acct: dict(SNAP))
    fake(monkeypatch, "equity_history", lambda acct, rng: {
        "range": rng, "points": [{"ts": 1766000000, "equity": 99.0}, {"ts": 1766003600, "equity": 100.0}],
        "start": 99.0, "end": 100.0, "change": 1.0, "change_pct": 1.01, "mismatch": None})
    fake(monkeypatch, "recent_orders", lambda acct: _orders())
    fake(monkeypatch, "recent_plan", lambda acct: None)
    monkeypatch.setattr(config.Account, "trading_client", lambda self: Trading())
    web.app.config["TESTING"] = True
    yield web.app.test_client()
    shutil.rmtree(d, ignore_errors=True)


def _orders():
    """A plain limit order and an option spread (a multi-leg order), flattened into legs the way core lists them."""
    from types import SimpleNamespace

    from alpaca.trading.enums import OrderClass, OrderSide, OrderStatus

    from pacabot_core import options
    when = datetime(2026, 12, 18, 17, 13, tzinfo=timezone.utc)

    def order(id, symbol, side, **kw):
        base = dict(id=id, symbol=symbol, side=side, status=OrderStatus.NEW, notional=None, qty=1,
                    filled_avg_price=None, filled_at=None, submitted_at=when, created_at=when,
                    client_order_id=f"x-{id}", limit_price=None, order_class=OrderClass.SIMPLE, legs=None)
        return SimpleNamespace(**{**base, **kw})

    legs = [order("l1", "SHOP260108C00162500", OrderSide.BUY, qty=11),
            order("l2", "SHOP260108C00170000", OrderSide.SELL, qty=11)]
    spread = order("p1", None, None, qty=11, limit_price=4.45, legs=legs, order_class=OrderClass.MLEG,
                   client_order_id="spread-open-SHOP-20261218")
    return options.flatten([spread, order("s1", "AAPL", OrderSide.BUY, qty=3, limit_price=190.5)])


def test_the_spec_is_valid_openapi(spec):
    validate(spec)


def _routes():
    """Flask rules with their params as {} -> methods."""
    out = {}
    for rule in web.app.url_map.iter_rules():
        shape = re.sub(r"<(?:[^:>]+:)?[^>]+>", "{}", rule.rule)
        out.setdefault(shape, set()).update(rule.methods - {"HEAD", "OPTIONS"})
    return out


def test_every_spec_path_is_a_route_with_its_methods(spec):
    routes = _routes()
    missing = []
    for path, item in spec["paths"].items():
        shape = re.sub(r"\{[^}]+\}", "{}", path)
        for method in item:
            if method != "parameters" and method.upper() not in routes.get(shape, set()):
                missing.append(f"{method.upper()} {path}")
    assert not missing, missing


def test_every_operation_has_a_tier(spec):
    tiers = [op.get("x-tier") for item in spec["paths"].values() for m, op in item.items() if m != "parameters"]
    assert set(tiers) <= {"required", "control", "experimental"}, tiers


# The reference server's other API routes, and why they aren't in the spec.
LEFT_OUT = {
    # hand out or replace an account's broker keys
    "GET /api/a/{}/direct", "POST /api/a/{}/direct/keys", "POST /api/a/{}/direct/remove", "POST /api/a/{}/keys",
    # moving accounts between two of the reference server's own engines
    "GET /api/a/{}/state", "POST /api/a/{}/state", "GET /api/a/{}/shadow", "POST /api/engine/mode",
    "POST /api/engine/takeover/{}", "POST /api/engine/handback/{}",
    # the server admin's own tools: the apps don't use them
    "GET /api/invites", "POST /api/invites/{}/revoke", "GET /api/users", "POST /api/users/{}/policy",
    "GET /api/statement-cards", "POST /api/statement-cards/{}/remove",
}


def test_every_api_route_is_in_the_spec_or_left_out_on_purpose(spec):
    routes = {f"{m} {shape}" for shape, methods in _routes().items() if shape.startswith("/api/") for m in methods}
    specified = {f"{m.upper()} {re.sub(r'{[^}]+}', '{}', path)}"
                 for path, item in spec["paths"].items() for m in item if m != "parameters"}
    assert not routes - specified - LEFT_OUT, "add these to the spec as experimental, or to LEFT_OUT"
    assert not LEFT_OUT - routes, "these are gone from the server"
    assert not LEFT_OUT & specified


def _errors(spec, path, method, value, status="200"):
    schema = spec["paths"][path][method]["responses"][status]
    if "$ref" in schema:
        schema = spec["components"]["responses"][schema["$ref"].rsplit("/", 1)[1]]
    schema = dict(schema["content"]["application/json"]["schema"], components=spec["components"])
    return [f"{list(e.absolute_path)}: {e.message[:200]}" for e in OAS31Validator(schema).iter_errors(value)]


@pytest.mark.parametrize("url,path", [
    ("/api/whoami", "/api/whoami"),
    ("/api/accounts", "/api/accounts"),
    ("/api/widget", "/api/widget"),
    ("/api/strategies", "/api/strategies"),
    (f"/api/a/{ACCOUNT}", "/api/a/{id}"),
    (f"/api/a/{ACCOUNT}/summary", "/api/a/{id}/summary"),
    (f"/api/a/{ACCOUNT}/orders", "/api/a/{id}/orders"),
    (f"/api/a/{ACCOUNT}/plan", "/api/a/{id}/plan"),
    (f"/api/a/{ACCOUNT}/details", "/api/a/{id}/details"),
    (f"/api/a/{ACCOUNT}/history?range=1D", "/api/a/{id}/history"),
])
def test_answers_match_the_spec(spec, client, url, path):
    resp = client.get(url, environ_base=LOCAL)
    assert resp.status_code == 200, resp.get_json()
    errors = _errors(spec, path, "get", resp.get_json())
    assert not errors, errors


def test_the_account_shows_up_with_a_snapshot(client):
    accounts = client.get("/api/accounts", environ_base=LOCAL).get_json()["accounts"]
    assert [a["id"] for a in accounts] == [ACCOUNT]
    assert accounts[0]["snapshot"]["equity"] == 100.0


def test_settings_answer_matches_the_spec(spec, client):
    resp = client.post(f"/api/a/{ACCOUNT}/settings", json={"values": {"TRADING_MODE": "paused"}},
                       headers={"X-Pacabot-Client": "1"}, environ_base=LOCAL)
    assert resp.status_code == 200, resp.get_json()
    assert not _errors(spec, "/api/a/{id}/settings", "post", resp.get_json())


def test_unknown_account_is_a_404_with_an_error(spec, client):
    resp = client.get("/api/a/nosuch/summary", environ_base=LOCAL)
    assert resp.status_code == 404
    assert not _errors(spec, "/api/a/{id}/summary", "get", resp.get_json(), "404")


@pytest.mark.parametrize("path", ["/api/whoami", "/api/a/nope"])
def test_every_answer_says_the_specs_major_version(spec, client, path):
    headers = client.get(path, environ_base=LOCAL).headers
    major = int(spec["info"]["version"].split(".")[0])
    assert int(headers["X-Pacabot-API"]) == major
    assert 1 <= int(headers["X-Pacabot-API-Oldest"]) <= major


def test_posts_need_the_client_header(client):
    resp = client.post(f"/api/a/{ACCOUNT}/notes", json={"text": "hi"}, environ_base=LOCAL)
    assert resp.status_code == 403


def test_the_documented_pairing_link_is_the_one_the_server_makes(spec):
    link = pairing.payload("CODE", ["https://a.example", "https://b.example"])
    assert link == "pacabot://pair?c=CODE&u=https%3A%2F%2Fa.example&u=https%3A%2F%2Fb.example"
    with open(GUIDE_PATH) as f:
        guide = f.read()
    claim = spec["paths"]["/api/pair/claim"]["post"]["description"]
    for text in (guide, claim):
        assert "pacabot://pair?c=<code>&u=" in text


# ---------- experimental endpoints ----------

POST = {"headers": {"X-Pacabot-Client": "1"}, "environ_base": LOCAL}


def _check(spec, resp, path, method="get"):
    assert resp.status_code == 200, resp.get_json()
    assert not _errors(spec, path, method, resp.get_json())
    return resp.get_json()


@pytest.mark.parametrize("path", ["/api/providers", "/api/engine", "/api/usage", "/api/outside",
                                  "/api/a/{id}/proposals", "/api/a/{id}/sharing"])
def test_experimental_answers_match_the_spec(spec, client, monkeypatch, path):
    monkeypatch.setattr(lease, "holder", lambda c: ("engine-1", 2.5))
    fake(monkeypatch, "broker_up", lambda: True)
    fake(monkeypatch, "broker_public", lambda: {"up": True, "state": "operational", "notice": "", "until": None})
    _check(spec, client.get(path.replace("{id}", ACCOUNT), environ_base=LOCAL), path)


def test_benchmarks_match_the_spec(spec, client, monkeypatch):
    import pandas as pd
    index = pd.MultiIndex.from_tuples([("SPY", datetime(2026, 12, 18, 15, tzinfo=timezone.utc))])

    class Data:
        def get_stock_bars(self, req):
            from types import SimpleNamespace
            return SimpleNamespace(df=pd.DataFrame({"close": [600.5]}, index=index))

    fake(monkeypatch, "broker_up", lambda: True)
    monkeypatch.setattr(config.Account, "data_client", lambda self: Data())
    out = _check(spec, client.get(f"/api/a/{ACCOUNT}/benchmarks?range=1W", environ_base=LOCAL), "/api/a/{id}/benchmarks")
    assert [len(s["points"]) for s in out["series"]] == [1, 0]


def test_a_trade_matches_the_spec(spec, client, monkeypatch):
    from types import SimpleNamespace

    from alpaca.trading.enums import OrderSide, OrderStatus

    from pacabot_core import trade_story
    when = datetime(2026, 12, 18, 17, 13, tzinfo=timezone.utc)
    order = SimpleNamespace(id="o1", symbol="AAPL", side=OrderSide.SELL, status=OrderStatus.FILLED, qty=3, filled_qty=3,
                            filled_avg_price=190.5, filled_at=when, submitted_at=when, limit_price=None,
                            client_order_id="exit-AAPL-20261218")
    monkeypatch.setattr(config.Account, "trading_client", lambda self: SimpleNamespace(get_order_by_id=lambda i: order))
    monkeypatch.setattr(trade_story, "_bars", lambda *a: [(when, 190.0)])
    row = {"symbol": "AAPL", "key": "", "avg_cost": "", "ref_price": ""}
    fake(monkeypatch, "trade_log", lambda acct, limit=0: [  # newest first
        {**row, "order_id": "o1", "side": "sell", "time": when.isoformat(), "reason": "stop-loss", "avg_cost": "200",
         "ref_price": "191", "key": "exit-AAPL-20261218"},
        {**row, "order_id": "o0", "side": "buy", "time": when.isoformat(), "reason": "uptrend",
         "key": "entry-AAPL-20261217"}])
    out = _check(spec, client.get(f"/api/a/{ACCOUNT}/orders/o1", environ_base=LOCAL), "/api/a/{id}/orders/{order_id}")
    assert out["entry"] and out["levels"] and out["metrics"] and out["glossary"]


def test_a_symbol_matches_the_spec(spec, client, monkeypatch):
    from pacabot_core import symbol_info
    fake(monkeypatch, "broker_up", lambda: True)
    monkeypatch.setattr(symbol_info, "_asset", lambda *a: {
        "name": "Direxion Daily META Bull 2X Shares", "exchange": "NASDAQ", "class": "us_equity",
        "maintenance_margin_requirement": 50})
    monkeypatch.setattr(symbol_info, "_today", lambda *a: {"price": 31.0, "prev_close": 30.0, "change": 1.0, "change_pct": 3.3})
    monkeypatch.setattr(symbol_info, "_days", lambda *a: [{"date": "2026-12-24", "close": 31.2}])
    monkeypatch.setattr(symbol_info, "_news", lambda *a: [{"headline": "News", "source": None, "time": None, "url": None}])
    monkeypatch.setattr(symbol_info, "entries", lambda *a: [{"time": "2026-12-18T17:13:00+00:00", "price": 30.0, "qty": 2.0}])
    path = "/api/a/{id}/symbols/{symbol}"
    out = _check(spec, client.get(f"/api/a/{ACCOUNT}/symbols/METU", environ_base=LOCAL), path)
    assert out["missing"] == [] and out["leverage"] == 2 and out["entries"]
    _check(spec, client.get(f"/api/a/{ACCOUNT}/symbols/BTC/USD", environ_base=LOCAL), path)


def test_a_switch_preview_matches_the_spec(spec, client, monkeypatch):
    from types import SimpleNamespace
    held = [SimpleNamespace(symbol="AAPL", market_value="100", unrealized_plpc="-0.5",
                            asset_class=SimpleNamespace(value="us_equity"))]
    monkeypatch.setattr(config.Account, "trading_client", lambda self: SimpleNamespace(get_all_positions=lambda: held))
    fake(monkeypatch, "load_watchlist", lambda acct: [])
    out = _check(spec, client.get(f"/api/a/{ACCOUNT}/switch-preview?to=momentum", environ_base=LOCAL),
                 "/api/a/{id}/switch-preview")
    assert out["leftovers"][0]["stop_now"] and out["preset"]


def test_deciding_a_proposal_matches_the_spec(spec, client):
    from pacabot_core import proposals
    acct = config.Account(ACCOUNT)
    proposals._save(acct, [{"id": "p1", "key": "k", "symbol": "AAPL", "side": "buy", "kind": "entry", "reason": "uptrend",
                            "notional": 50.0, "qty": None, "price": 190.5, "part": False, "status": "pending",
                            "created": datetime.now(timezone.utc).isoformat(), "expires": "2099-01-01T00:00:00+00:00"}])
    assert client.get(f"/api/a/{ACCOUNT}/proposals", environ_base=LOCAL).get_json()["proposals"]
    out = _check(spec, client.post(f"/api/a/{ACCOUNT}/proposals/p1/reject", json={}, **POST),
                 "/api/a/{id}/proposals/{proposal_id}/{decision}", "post")
    assert out["proposal"]["status"] == "rejected"
    again = client.post(f"/api/a/{ACCOUNT}/proposals/p1/reject", json={}, **POST)
    assert again.status_code == 409
    assert not _errors(spec, "/api/a/{id}/proposals/{proposal_id}/{decision}", "post", again.get_json(), "409")


def test_sharing_matches_the_spec(spec, client):
    base = f"/api/a/{ACCOUNT}"
    _check(spec, client.post(f"{base}/viewers", json={"viewers": ["viewer@example.com"]}, **POST), "/api/a/{id}/viewers", "post")
    out = _check(spec, client.post(f"{base}/shares", json={"level": "details"}, **POST), "/api/a/{id}/shares", "post")
    assert out["links"] and out["viewers"]
    out = _check(spec, client.post(f"{base}/shares/{out['links'][0]['id']}/revoke", json={}, **POST),
                 "/api/a/{id}/shares/{share_id}/revoke", "post")
    assert out["links"] == []


def test_run_now_matches_the_spec(spec, client, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: None)
    out = _check(spec, client.post("/api/engine/run", json={}, **POST), "/api/engine/run", "post")
    assert out["started"] == [ACCOUNT]
    out = _check(spec, client.post(f"/api/a/{ACCOUNT}/run", json={}, **POST), "/api/a/{id}/run", "post")
    assert out["started"] == [ACCOUNT]
    fake(monkeypatch, "_pass_alive", lambda: True)
    busy = client.post(f"/api/a/{ACCOUNT}/run", json={}, **POST)
    assert busy.status_code == 409 and not _errors(spec, "/api/a/{id}/run", "post", busy.get_json(), "409")


def test_adding_an_account_matches_the_spec(spec, client, monkeypatch):
    fake(monkeypatch, "create_paper_account", lambda *a: "new-account")
    body = {"name": "New", "key": "PKTEST", "secret": "x", "strategy": "trend"}
    _check(spec, client.post("/api/accounts", json=body, **POST), "/api/accounts", "post")


def test_removing_an_account_matches_the_spec(spec, client):
    os.makedirs(os.path.join(ACCOUNTS_DIR, "..", "logs"), exist_ok=True)
    _check(spec, client.post(f"/api/a/{ACCOUNT}/remove", json={}, **POST), "/api/a/{id}/remove", "post")
    assert client.get("/api/accounts", environ_base=LOCAL).get_json()["accounts"] == []
    shutil.rmtree(os.path.join(ACCOUNTS_DIR, ".removed"), ignore_errors=True)


def test_adding_devices_and_people_matches_the_spec(spec, client, monkeypatch):
    monkeypatch.setattr(pairing, "addresses", lambda *a: ["https://a.example"])
    fake(monkeypatch, "TRUST", {"local", "token"})
    _check(spec, client.post("/api/pair", json={}, **POST), "/api/pair", "post")
    body = {"user": "new@example.com", "days": 7,
            "policy": {"defaults": {"STRATEGY": "trend"}, "locked": ["STRATEGY"], "caps": {"MAX_ORDER_NOTIONAL": 500}}}
    out = _check(spec, client.post("/api/invites", json=body, **POST), "/api/invites", "post")
    assert out["code"] and out["policy"]["caps"]


def test_outside_accounts_match_the_spec(spec, client, monkeypatch):
    from pacabot_core import outside
    monkeypatch.setattr(config.Account, "data_client", lambda self: None)
    monkeypatch.setattr(outside, "market", lambda c, pts: [
        {"symbol": "SPY", "name": "S&P 500", "start_month": "2026-10",
         "points": [{"month": "2026-11", "close": 600.0, "total_pct": 1.0}]}])
    one = "/api/outside/{outside_id}"

    def post(path, body, **ids):
        return _check(spec, client.post(path.format(**ids), json=body, **POST), path, "post")

    old = post("/api/outside", {"name": "Old IRA"})["id"]
    ids = {"outside_id": post("/api/outside", {"name": "IRA"})["id"]}
    post(one + "/months", {"month": "2026-10", "end": 1000}, **ids)
    out = post(one + "/months", {
        "month": "2026-11", "begin": 1000, "end": 1100, "flow": 50, "source": "statement", "fee": 1, "fee_rate": 0.9,
        "unvested": 10, "since": "2026-09", "holdings": [{"name": "A fund", "symbol": "FUND", "shares": 2, "price": 5, "value": 10}]},
        **ids)
    assert out["market"] and out["holdings"]["rows"] and out["points"][-1]["since"]
    post(one + "/match", {"key": "a" * 64}, **ids)
    post(one + "/continues", {"into": ids["outside_id"]}, outside_id=old)
    assert _check(spec, client.get(one.format(**ids), environ_base=LOCAL), one)["continued_from"] == [old]
    _check(spec, client.get("/api/outside", environ_base=LOCAL), "/api/outside")
    post(one + "/name", {"name": "Roth IRA"}, **ids)
    post(one + "/months/{month}/remove", {}, month="2026-10", **ids)
    post(one + "/remove", {}, **ids)
    post(one + "/remove", {}, outside_id=old)


def test_a_statement_card_matches_the_spec(spec, client):
    _check(spec, client.post("/api/statement-cards", json={"text": "Total value 1,234.56"}, **POST), "/api/statement-cards", "post")
