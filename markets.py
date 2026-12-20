"""Live market prices: crypto from CoinGecko and stocks/indexes from Stooq (both free, no key needed).

Results are cached for a short time so the free services aren't called on every page load.
"""

import csv
import io
import json
import time
import urllib.request

CACHE_SECONDS = 60
_cache = {"time": 0, "data": None}

CRYPTO_IDS = ["bitcoin", "ethereum", "solana", "ripple", "cardano", "dogecoin"]

# Stooq symbol -> name shown on the site
STOCKS = {
    "^ukx": "FTSE 100",
    "^spx": "S&P 500",
    "^ndq": "Nasdaq 100",
    "aapl.us": "Apple",
    "msft.us": "Microsoft",
    "nvda.us": "Nvidia",
    "tsla.us": "Tesla",
    "amzn.us": "Amazon",
    "gbpusd": "GBP / USD",
}


def _get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "TrustwideBank/1.0"})
    with urllib.request.urlopen(request, timeout=8) as response:
        return response.read().decode("utf-8")


def fetch_crypto():
    """Price in GBP, 24-hour change and a 7-day price history for each coin."""
    url = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=gbp"
           f"&ids={','.join(CRYPTO_IDS)}&sparkline=true&price_change_percentage=24h")
    coins = json.loads(_get(url))
    return [{
        "name": c["name"],
        "symbol": c["symbol"].upper(),
        "image": c.get("image"),
        "price": c["current_price"],
        "change": c.get("price_change_percentage_24h") or 0,
        # Keep about one point every 4 hours so the chart data stays small
        "history": (c.get("sparkline_in_7d") or {}).get("price", [])[::4],
    } for c in coins]


def fetch_stocks():
    """Latest price and change since today's open for each stock or index (Stooq quotes are delayed)."""
    url = "https://stooq.com/q/l/?s=" + "+".join(STOCKS) + "&f=sd2t2ohlc&h&e=csv"
    rows = csv.DictReader(io.StringIO(_get(url)))
    results = []
    for row in rows:
        try:
            open_price, close = float(row["Open"]), float(row["Close"])
        except (KeyError, ValueError):  # symbol had no data today
            continue
        symbol = row["Symbol"].lower()
        results.append({
            "name": STOCKS.get(symbol, row["Symbol"]),
            "symbol": symbol.upper().replace(".US", "").replace("^", ""),
            "price": close,
            "change": (close - open_price) / open_price * 100 if open_price else 0,
            # US shares are priced in dollars; indexes are points and GBP/USD is a rate
            "currency": "$" if symbol.endswith(".us") else "",
        })
    return results


def get_markets():
    """Return cached market data, refreshing it if it is older than CACHE_SECONDS."""
    if _cache["data"] and time.time() - _cache["time"] < CACHE_SECONDS:
        return _cache["data"]

    data = {"crypto": [], "stocks": [], "errors": []}
    for key, fetch in (("crypto", fetch_crypto), ("stocks", fetch_stocks)):
        try:
            data[key] = fetch()
        except Exception as error:  # network problems or the service changed its format
            data["errors"].append(f"{key}: {error}")
            if _cache["data"]:  # fall back to the last good prices
                data[key] = _cache["data"][key]

    data["updated"] = time.strftime("%H:%M:%S")
    _cache.update(time=time.time(), data=data)
    return data
