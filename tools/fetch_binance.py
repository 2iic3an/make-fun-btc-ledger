import json, sys, time, urllib.request
from datetime import datetime, timezone

# Fetch real Binance 15m klines (public, no key) for 72h windows, build ratio candles.
# Symbols: ETHBTC, SOLBTC direct; RAY via RAYUSDT/BTCUSDT; BTC via BTCUSDT.
# Output CSV: t,BTC_o,BTC_h,BTC_l,BTC_c,ETH_o,...,SOL_...,RAY_... (USD ints at scale 1e12)
WINDOWS = {
    "w_practice_dec01": ("2026-12-01T00:00:00Z", "2026-12-04T00:00:00Z"),
    "w_dec04": ("2026-12-04T00:00:00Z", "2026-12-07T00:00:00Z"),
    "w_nov27": ("2026-11-27T00:00:00Z", "2026-11-30T00:00:00Z"),
    "w_nov24": ("2026-11-24T00:00:00Z", "2026-11-27T00:00:00Z"),
    "w_nov17": ("2026-11-17T00:00:00Z", "2026-11-20T00:00:00Z"),
    "w_nov10": ("2026-11-10T00:00:00Z", "2026-11-13T00:00:00Z"),
}

def ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)

def klines(symbol, start_ms, end_ms):
    url = (f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=15m"
           f"&startTime={start_ms}&endTime={end_ms}&limit=1000")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    # kline: [open_time, open, high, low, close, volume, close_time, ...]
    return {int(k[0]) + 900000: (k[1], k[2], k[3], k[4]) for k in data}  # key by close ms

def scaled(x):
    # decimal string -> int at scale 1e12, exact via Decimal
    from decimal import Decimal
    return int(Decimal(x) * Decimal(10 ** 12))

for name, (s, e) in WINDOWS.items():
    s_ms, e_ms = ts(s), ts(e)
    out = {}
    for sym in ("ETHBTC", "SOLBTC", "BTCUSDT", "RAYUSDT"):
        out[sym] = klines(sym, s_ms, e_ms)
        time.sleep(0.2)
    times = sorted(set(out["BTCUSDT"]) & set(out["ETHBTC"]) & set(out["SOLBTC"]) & set(out["RAYUSDT"]))
    rows = []
    for t in times:
        btc = out["BTCUSDT"][t]
        row = {"t": t, "BTC_o": scaled(btc[0]), "BTC_h": scaled(btc[1]), "BTC_l": scaled(btc[2]), "BTC_c": scaled(btc[3])}
        for asset, sym in (("ETH", "ETHBTC"), ("SOL", "SOLBTC")):
            k = out[sym][t]
            # ratio USD price = symbol price (in BTC) * BTC USD price
            for j, key in enumerate(("o", "h", "l", "c")):
                row[f"{asset}_{key}"] = scaled(k[j]) * scaled(btc[j]) // 10 ** 12
        k = out["RAYUSDT"][t]
        for j, key in enumerate(("o", "h", "l", "c")):
            row[f"RAY_{key}"] = scaled(k[j])
        rows.append(row)
    import csv
    path = f"tools/data/{name}.csv"
    with open(path, "w", newline="") as f:
        wtr = csv.DictWriter(f, fieldnames=["t"] + [f"{a}_{k}" for a in ("BTC", "ETH", "SOL", "RAY") for k in ("o", "h", "l", "c")])
        wtr.writeheader()
        wtr.writerows(rows)
    print(name, "candles:", len(rows), "->", path)
