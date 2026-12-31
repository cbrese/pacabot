"""Runs the shared fixtures (fixtures/, read its README) on the reference server. The apps' tests run the same files."""
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from test_openapi import LOCAL, POST, client, fake  # noqa: F401  (client is a fixture)

FOLDER = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def cases(name, part=None):
    with open(os.path.join(FOLDER, f"{name}.json")) as f:
        found = json.load(f)
    found = found[part] if part else found
    return [pytest.param(c, id=str(c.get("case") or c.get("from"))) for c in found]


def differences(got, want, at=""):
    """Where `got` isn't what the fixture says (README: only named fields count, lists match in full)."""
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return [f"{at}: {got!r}, not an object"]
        return [d for k, v in want.items() for d in differences(got.get(k), v, f"{at}.{k}")]
    if isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            return [f"{at}: {got!r}, not {len(want)} long"]
        return [d for i, v in enumerate(want) for d in differences(got[i], v, f"{at}[{i}]")]
    if isinstance(want, (int, float)) and not isinstance(want, bool) and isinstance(got, (int, float)):
        return [] if abs(got - want) < 1e-6 else [f"{at}: {got} instead of {want}"]
    return [] if got == want else [f"{at}: {got!r} instead of {want!r}"]


def bars(closes):
    """Month-end closes as the daily bars the server asks Alpaca for."""
    import pandas as pd
    rows = [(s, datetime(int(m[:4]), int(m[5:]), 28, tzinfo=timezone.utc), c) for s, by in closes.items() for m, c in sorted(by.items())]
    index = pd.MultiIndex.from_tuples([r[:2] for r in rows], names=["symbol", "timestamp"])
    return SimpleNamespace(df=pd.DataFrame({"close": [r[2] for r in rows]}, index=index))


def outside_story(client, monkeypatch, case):  # noqa: F811
    """Runs a story's steps through the API; the accounts by the fixture's names."""
    from pacabot_core import config
    closes = case.get("closes", {"SPY": {"2000-01": 1}})
    monkeypatch.setattr(config.Account, "data_client", lambda self: SimpleNamespace(get_stock_bars=lambda req: bars(closes)))
    fake(monkeypatch, "cached", lambda key, load, *args, **kw: load())
    ids = {}
    for step in case["steps"]:
        if "create" in step:
            path, body = "", {"name": step["name"]}
        elif "month" in step:
            path, body = f"/{ids[step['month']]}/months", {"source": "statement", **step["values"]}
        elif "remove" in step:
            path, body = f"/{ids[step['remove']]}/months/{step['which']}/remove", {}
        elif "rename" in step:
            path, body = f"/{ids[step['rename']]}/name", {"name": step["name"]}
        else:
            path, body = f"/{ids[step['continue']]}/continues", {"into": ids[step["into"]]}
        answer = client.post("/api/outside" + path, json=body, **POST)
        said = answer.get_json()
        assert (answer.status_code, said.get("error")) == ((400, step["error"]) if "error" in step else (200, None)), step
        if "create" in step and "error" not in step:
            ids[step["create"]] = said["id"]
    out = {}
    for name, id in ids.items():
        out[name] = client.get(f"/api/outside/{id}", environ_base=LOCAL).get_json()
        out[name]["market"] = {line["symbol"]: line["points"] for line in out[name]["market"]}
    return out


@pytest.mark.parametrize("case", cases("outside"))
def test_outside_accounts(client, monkeypatch, tmp_path, case):  # noqa: F811
    from pacabot_core import outside
    monkeypatch.setattr(outside, "DIR", str(tmp_path))
    assert differences(outside_story(client, monkeypatch, case), case["expect"]) == []


@pytest.mark.parametrize("case", cases("names", "companies"))
def test_company_names(case):
    from pacabot_core.web.asset_info import clean_name
    assert clean_name(case["from"]) == case["to"]


@pytest.mark.parametrize("case", cases("names", "symbols"))
def test_symbols_in_words(case):
    from pacabot_core.web.asset_info import plain_symbol
    assert plain_symbol(case["from"]) == case["to"]


@pytest.mark.parametrize("case", cases("names", "order_keys"))
def test_what_an_orders_key_says(case):
    from pacabot_core.web.order_views import _order_kind
    assert _order_kind(case["from"]) == case["to"]


def _order(row):
    """Alpaca's JSON as the client library gives it: times parsed, the side an enum, numbers still text."""
    when = row.get("filled_at")
    return SimpleNamespace(**{**row, "side": SimpleNamespace(value=row["side"]),
                              "filled_at": datetime.fromisoformat(when) if when else None})


@pytest.mark.parametrize("case", cases("prices", "buys"))
def test_the_buys_behind_a_holding(case):
    from pacabot_core import symbol_info
    position = {"unrealized_pl": "0", "unrealized_plpc": "0", "market_value": "0", "cost_basis": "0", "current_price": "0",
                "qty_available": case["position"]["qty"], **case["position"]}
    position["asset_class"] = SimpleNamespace(value="crypto" if "/" in case["symbol"] else "us_equity")
    acct = SimpleNamespace(trading_client=lambda: SimpleNamespace(
        get_open_position=lambda symbol: SimpleNamespace(**position), get_orders=lambda req: [_order(o) for o in case["orders"]]))
    try:
        buys = [{"price": e["price"], "qty": e["qty"]} for e in symbol_info.entries(acct, case["symbol"])]
    except ValueError:
        buys = None
    assert differences(buys, case["expect"]) == []


@pytest.mark.parametrize("case", cases("prices", "today"))
def test_todays_change(monkeypatch, case):
    from alpaca.data import historical

    from pacabot_core import symbol_info
    now = datetime.now(timezone.utc)

    def bar(row, at):
        return row and SimpleNamespace(timestamp=at, open=row["o"], high=row["h"], low=row["l"], close=row["c"])
    raw = case["snapshot"]
    snap = SimpleNamespace(latest_trade=raw.get("latestTrade") and SimpleNamespace(price=raw["latestTrade"]["p"]),
                           daily_bar=bar(raw.get("dailyBar"), now if case["session"] else now - timedelta(days=5)),
                           previous_daily_bar=bar(raw.get("prevDailyBar"), now - timedelta(days=6)))
    data = SimpleNamespace(get_stock_snapshot=lambda req: {case["symbol"]: snap}, get_crypto_snapshot=lambda req: {case["symbol"]: snap})
    monkeypatch.setattr(historical, "CryptoHistoricalDataClient", lambda: data)
    acct = SimpleNamespace(data_client=lambda: data)
    assert differences(symbol_info._today(acct, case["symbol"], "/" in case["symbol"]), case["expect"]) == []


@pytest.mark.parametrize("case", cases("prices", "jumps"))
def test_jumps_leave_a_value_chart(case):
    from pacabot_core.web.account_data import _drop_phantom_jumps
    points = [{"ts": i, "equity": v} for i, v in enumerate(case["values"])]
    assert differences([p["equity"] for p in _drop_phantom_jumps(points)], case["expect"]) == []
