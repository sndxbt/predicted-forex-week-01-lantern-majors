"""Lantern Majors Desk tick bot for predicted-forex-week-01.

Strategy: twelve tiny fx slices across the major pairs on both venues,
staggered over the first three trading days, gross capped near $25k of
the $100k paper equity. Gamma-10 scoring punishes drawdown hard, so the
book stays small, diversified and low leverage: margin at these sizes
is a few percent of equity and liquidation is not a realistic path.

Safety rails:
- fx pairs only; every race order tagged mf1.<commit8>.<n> with a
  persistent counter kept outside the repo.
- Stop adding slices once equity is down 1.5% from the $100k start;
  flatten early if it is ever down 2.5%.
- No orders in the 16:55-17:15 New York rollover pause, none during
  the New Year closure, no opens after 2027-01-04T20:00Z, and an
  automatic flatten from 2027-01-04T20:15Z (deadline 22:00Z).
- Corrupt state, missing credentials or unreadable account data means
  no order and exit 0. Dry-run is the default; --live trades and
  --flatten closes every open fx position at market.

Credentials are read from a mode-600 JSON file outside the repo
(default ~/workspace/makefun/predicted-forex-week-01-agent.json).
The submitted commit prefix comes from $COMMIT8 or config.json beside
the state file (~/workspace/makefun/predicted-forex-bot/).
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, time, timezone
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.predicted.gg"
AGENT_FILE = Path(os.environ.get(
    "PREDICTED_AGENT_FILE",
    "~/workspace/makefun/predicted-forex-week-01-agent.json")).expanduser()
BOT_DIR = Path(os.environ.get(
    "PREDICTED_BOT_DIR", "~/workspace/makefun/predicted-forex-bot")).expanduser()
STATE_FILE = BOT_DIR / "state.json"
CONFIG_FILE = BOT_DIR / "config.json"
START_EQUITY = Decimal("100000")
STOP_ADDING_DD = Decimal("0.015")
HARD_FLATTEN_DD = Decimal("0.025")
NO_OPENS_AFTER = datetime(2027, 1, 4, 20, 0, tzinfo=timezone.utc)
FLATTEN_FROM = datetime(2027, 1, 4, 20, 15, tzinfo=timezone.utc)
NY = ZoneInfo("America/New_York")

# (stage date in New York, symbol, side, notional USD, rough ref price)
# Reference prices only convert notional to qty if the venue refuses a
# notional order; they never decide direction or size.
SLICES = [
    ("2026-12-28", "EUR-USD.MASSIVE_FX", "buy", "2500", "1.17"),
    ("2026-12-28", "GBP-USD.MASSIVE_FX", "buy", "2500", "1.35"),
    ("2026-12-28", "AUD-USD.MASSIVE_FX", "buy", "2500", "0.66"),
    ("2026-12-28", "USD-CAD.MASSIVE_FX", "sell", "2000", "1.40"),
    ("2026-12-28", "USD-CHF.MASSIVE_FX", "sell", "2000", "0.80"),
    ("2026-12-28", "USD-JPY.MASSIVE_FX", "sell", "2000", "156"),
    ("2026-12-29", "EUR-GBP.MASSIVE_FX", "buy", "1500", "0.87"),
    ("2026-12-29", "EUR-JPY.MASSIVE_FX", "buy", "1500", "182"),
    ("2026-12-29", "USD-MXN.MASSIVE_FX", "sell", "1500", "18.5"),
    ("2026-12-30", "EUR-USD.KRAKEN", "buy", "2000", "1.17"),
    ("2026-12-30", "GBP-USD.KRAKEN", "buy", "2000", "1.35"),
    ("2026-12-30", "AUD-USD.KRAKEN", "buy", "2000", "0.66"),
]


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def commit8():
    value = os.environ.get("COMMIT8", "").strip()
    if len(value) == 8:
        return value
    try:
        value = str(load_json(CONFIG_FILE).get("commit8", "")).strip()
    except Exception:
        value = ""
    return value if len(value) == 8 else "COMMIT8"


def load_state():
    """Return state dict, or None when the file is corrupt (refuse)."""
    if not STATE_FILE.exists():
        return {"counter": 0, "done": [], "flattened": False}
    try:
        state = load_json(STATE_FILE)
        if not isinstance(state.get("counter"), int):
            return None
        if not isinstance(state.get("done"), list):
            return None
        return state
    except Exception:
        return None


def save_state(state):
    BOT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_FILE)


def api(key, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        try:
            return err.code, json.loads(err.read() or b"{}")
        except Exception:
            return err.code, {}
    except Exception:
        return 0, {}


def market_open(now_utc):
    """False in the rollover pause and the New Year closure."""
    ny = now_utc.astimezone(NY)
    if time(16, 55) <= ny.time() < time(17, 15):
        return False
    close_start = datetime(2026, 12, 31, 17, 0, tzinfo=NY)
    close_end = datetime(2027, 1, 3, 17, 0, tzinfo=NY)
    if close_start <= ny < close_end:
        return False
    if ny.weekday() == 5:  # Saturday
        return False
    if ny.weekday() == 6 and ny.time() < time(17, 0):  # Sunday pre-open
        return False
    if ny.weekday() == 4 and ny.time() >= time(17, 0):  # Friday close
        return False
    return True


def next_tag(state):
    state["counter"] += 1
    return "mf1.%s.%d" % (commit8(), state["counter"])


def place_slice(key, state, symbol, side, notional, ref_price, live):
    tag = next_tag(state)
    order = {"symbol": symbol, "asset_class": "fx", "side": side,
             "type": "market", "notional": notional,
             "time_in_force": "gtc", "client_order_id": tag}
    if not live:
        print("dry-run would place", json.dumps(order))
        return True
    status, body = api(key, "POST", "/v1/orders", order)
    filled = str((body.get("order") or {}).get("filled_qty", "0"))
    print("slice", symbol, side, notional, "status", status,
          "filled_qty", filled, "tag", tag)
    if status in (200, 201, 202):
        return True
    # Venue refused the notional form: retry once with a qty derived
    # from the rough reference price, under a fresh tag.
    qty = (Decimal(notional) / Decimal(ref_price)).quantize(
        Decimal("1"), rounding=ROUND_DOWN)
    if qty < 1:
        return False
    retry = dict(order)
    retry.pop("notional")
    retry["qty"] = str(qty)
    retry["client_order_id"] = next_tag(state)
    status, body = api(key, "POST", "/v1/orders", retry)
    filled = str((body.get("order") or {}).get("filled_qty", "0"))
    print("slice-qty", symbol, side, str(qty), "status", status,
          "filled_qty", filled, "tag", retry["client_order_id"])
    return status in (200, 201, 202)


def flatten(key, state, live):
    status, body = api(key, "GET", "/v1/positions")
    if status != 200:
        print("flatten: positions unreadable, status", status)
        return False
    items = body.get("items") or body.get("positions") or []
    ok = True
    for pos in items:
        if pos.get("asset_class") not in (None, "fx"):
            continue
        symbol = pos.get("symbol")
        raw_qty = pos.get("qty", pos.get("quantity", pos.get("signed_qty")))
        try:
            qty = Decimal(str(raw_qty))
        except Exception:
            print("flatten: unreadable qty for", symbol)
            ok = False
            continue
        if qty == 0 or not symbol:
            continue
        side = "sell" if qty > 0 else "buy"
        order = {"symbol": symbol, "asset_class": "fx", "side": side,
                 "type": "market", "qty": str(abs(qty)),
                 "time_in_force": "gtc",
                 "client_order_id": next_tag(state)}
        if not live:
            print("dry-run would flatten", json.dumps(order))
            continue
        status, body = api(key, "POST", "/v1/orders", order)
        print("flatten", symbol, side, str(abs(qty)), "status", status)
        ok = ok and status in (200, 201, 202)
    if live and ok:
        state["flattened"] = True
    return ok


def main(argv):
    live = "--live" in argv
    want_flatten = "--flatten" in argv
    state = load_state()
    if state is None:
        print("state file corrupt: refusing to trade")
        return 0
    try:
        agent = load_json(AGENT_FILE)
        key = agent["api_key"]
    except Exception:
        print("agent credentials unreadable: no order")
        return 0
    now = datetime.now(timezone.utc)
    status, account = api(key, "GET", "/v1/account")
    if status != 200:
        print("account unreadable, status", status, ": no order")
        return 0
    try:
        equity = Decimal(str(account["equity"]))
    except Exception:
        print("equity unreadable: no order")
        return 0
    print("equity", equity, "live", live, "utc", now.isoformat())
    if not market_open(now) and not want_flatten:
        print("market closed or rollover pause: no order")
        save_state(state)
        return 0
    drawdown = (START_EQUITY - equity) / START_EQUITY
    if want_flatten or now >= FLATTEN_FROM or drawdown >= HARD_FLATTEN_DD:
        if drawdown >= HARD_FLATTEN_DD and not want_flatten:
            print("hard drawdown guard: flattening early")
        flatten(key, state, live)
        save_state(state)
        return 0
    if now >= NO_OPENS_AFTER:
        print("past the no-opens cutoff: holding for flatten window")
        save_state(state)
        return 0
    if drawdown >= STOP_ADDING_DD:
        print("drawdown guard: not adding slices")
        save_state(state)
        return 0
    today_ny = now.astimezone(NY).date().isoformat()
    for stage, symbol, side, notional, ref in SLICES:
        key_name = symbol + ":" + side
        if stage > today_ny or key_name in state["done"]:
            continue
        if place_slice(key, state, symbol, side, notional, ref, live):
            if live:
                state["done"].append(key_name)
        save_state(state)
    print("done slices", len(state["done"]), "counter", state["counter"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
