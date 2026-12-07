#!/usr/bin/env python3
"""Exact local replica of the make.fun btc-ledger/v1 replay + scorer.

Replicates sim/btc-ledger/ledger.ts (integer arithmetic, BigInt == Python int)
and sim/btc-ledger/dataset.ts (BTC-quoting of USD candles) from the house kit.
Used ONLY for local backtesting; the grader is the house engine.

Usage:
  python3 tools/sim.py --bot <path/to/main.py> [--data kit|binance:<csv>] [--twice]
  python3 tools/sim.py --analyze   (practice-window return stats + autocorr)
"""
import argparse, gzip, json, math, os, subprocess, sys

PBTC = 10 ** 12
START = PBTC
FEE_BPS = 30
BPS = 10_000
STEP_MS = 15 * 60_000
UNIVERSE = ["ETH", "SOL", "RAY"]
KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "kit", "unpacked",
                   "u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit")


def after_fee(x):
    return (x * (BPS - FEE_BPS)) // BPS


def value(qty, price):
    return (qty * price) // PBTC


def btc_quoted(asset, a, btc):
    """ledger.ts btcQuotedCandle: USD candles (ints) -> BTC-quoted candle."""
    o = (a["o"] * PBTC) // btc["o"]
    c = (a["c"] * PBTC) // btc["c"]
    h = max(o, c, (a["h"] * PBTC) // btc["l"])
    l = min(o, c, (a["l"] * PBTC) // btc["h"])
    return {"asset": asset, "t": a["t"], "o": o, "h": h, "l": l, "c": c, "v": 0}


def load_kit_steps():
    """Practice window steps from the kit dataset (Dec 1 00:15Z .. Dec 4 00:00Z)."""
    ds = os.path.join(KIT, "dataset")
    manifest = json.load(open(os.path.join(ds, "manifest.json")))
    w = manifest["window"]
    series = {}
    for name in ["BTC"] + UNIVERSE:
        rows = []
        with gzip.open(os.path.join(ds, "candles", name + ".ndjson.gz"), "rt") as f:
            for line in f:
                r = json.loads(line)
                rows.append({"t": r["t"], "o": int(r["o"]), "h": int(r["h"]),
                             "l": int(r["l"]), "c": int(r["c"])})
        series[name] = {r["t"]: r for r in rows}
    steps = []
    for k in range(w["steps"]):
        t = w["start_ms"] + (k + 1) * STEP_MS
        step = []
        b = series["BTC"].get(t)
        if b is not None:
            for asset in UNIVERSE:
                a = series[asset].get(t)
                if a is not None:
                    step.append(btc_quoted(asset, a, b))
        steps.append(step)
    return steps


def load_binance_steps(csv_path):
    """Steps from a Binance-ratio CSV: columns t,ETH_o,ETH_h,ETH_l,ETH_c,SOL_*,RAY_*,BTC_* (USD ints at scale 1e12)."""
    import csv
    rows = list(csv.DictReader(open(csv_path)))[:288]  # window is 288 closes; fetch returns 289
    steps = []
    for r in rows:
        t = int(r["t"])
        btc = {"t": t, "o": int(r["BTC_o"]), "h": int(r["BTC_h"]), "l": int(r["BTC_l"]), "c": int(r["BTC_c"])}
        step = []
        for asset in UNIVERSE:
            a = {"t": t, "o": int(r[asset + "_o"]), "h": int(r[asset + "_h"]),
                 "l": int(r[asset + "_l"]), "c": int(r[asset + "_c"])}
            step.append(btc_quoted(asset, a, btc))
        steps.append(step)
    return steps


def line_of(c):
    return ('{"asset":%s,"t":%d,"open":"%d","high":"%d","low":"%d","close":"%d","volume":"0"}'
            % (json.dumps(c["asset"]), c["t"], c["o"], c["h"], c["l"], c["c"]))


def parse_decision(line):
    """ledger.ts parseDecision: JS JSON semantics (20.0 and 2e1 count as 20)."""
    try:
        x = json.loads(line)
    except Exception:
        return None
    if not isinstance(x, dict):
        return None
    keys = ",".join(sorted(x.keys()))
    if x.get("action") == "hold":
        return {"action": "hold"} if keys == "action" else None
    if x.get("action") not in ("buy", "sell"):
        return None
    if keys != "action,pct":
        return None
    pct = x.get("pct")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return None
    if isinstance(pct, float):
        if not pct.is_integer():
            return None
        pct = int(pct)
    if pct < 20 or pct > 100:
        return None
    return {"action": x["action"], "pct": pct}


class Ledger:
    """Replica of LedgerEngine + scoreOf."""

    def __init__(self, universe, steps):
        self.universe = list(universe)
        self.steps = steps
        self.btc = START
        self.qty = {a: 0 for a in self.universe}
        self.latest = {}
        self.log = []
        self.curve = [START]
        self.trades = 0
        self.pending = []  # dicts: asset, side, amount, step

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def run(self, decide):
        last = len(self.steps) - 1
        for k, step in enumerate(self.steps):
            self._fill(k, step)
            for cd in step:
                self.latest[cd["asset"]] = cd["c"]
                self._decide_one(k, cd, decide(k, cd), k == last)
            self.curve.append(self.equity())
        for p in self.pending:
            self.log.append({"step": last, "asset": p["asset"], "kind": "rejected", "reason": "after_end"})
        self.pending = []
        for a in self.universe:
            q = self.qty[a]
            if q == 0:
                continue
            price = self.latest[a]
            gross = value(q, price)
            got = after_fee(gross)
            self.btc += got
            self.qty[a] = 0
            self.log.append({"step": last, "asset": a, "kind": "close", "price": price,
                             "qty": q, "btc": got, "fee": gross - got})
        self.curve.append(self.btc)

    def _decide_one(self, k, cd, line, is_last):
        d = parse_decision(line)
        if d is None:
            self.log.append({"step": k, "asset": cd["asset"], "kind": "rejected", "reason": "malformed"})
            return
        if d["action"] == "hold":
            self.log.append({"step": k, "asset": cd["asset"], "kind": "hold"})
            return
        if is_last:
            self.log.append({"step": k, "asset": cd["asset"], "kind": "rejected", "reason": "after_end"})
            return
        want = (self.equity() * d["pct"]) // 100
        if d["action"] == "buy":
            waiting = sum(p["amount"] for p in self.pending if p["side"] == "buy")
            if want > self.btc - waiting:
                self.log.append({"step": k, "asset": cd["asset"], "kind": "rejected", "reason": "insufficient_btc"})
                return
            self.pending.append({"asset": cd["asset"], "side": "buy", "amount": want, "step": k})
            return
        selling = sum(p["amount"] for p in self.pending if p["side"] == "sell" and p["asset"] == cd["asset"])
        left = self.qty[cd["asset"]] - selling
        if left <= 0:
            self.log.append({"step": k, "asset": cd["asset"], "kind": "rejected", "reason": "no_position"})
            return
        q = (want * PBTC) // cd["c"]
        if q == 0:
            self.log.append({"step": k, "asset": cd["asset"], "kind": "rejected", "reason": "zero_qty"})
            return
        self.pending.append({"asset": cd["asset"], "side": "sell", "amount": min(q, left), "step": k})

    def _fill(self, k, step):
        opens = {cd["asset"]: cd["o"] for cd in step}
        for p in self.pending:
            open_ = opens.get(p["asset"])
            if open_ is None:
                self.log.append({"step": k, "asset": p["asset"], "kind": "rejected", "reason": "no_candle"})
                continue
            if p["side"] == "buy":
                q = (after_fee(p["amount"]) * PBTC) // open_
                if q == 0:
                    self.log.append({"step": k, "asset": p["asset"], "kind": "rejected", "reason": "zero_qty"})
                    continue
                self.btc -= p["amount"]
                self.qty[p["asset"]] += q
                self.log.append({"step": k, "asset": p["asset"], "kind": "fill", "side": "buy",
                                 "price": open_, "qty": q, "btc": p["amount"],
                                 "fee": p["amount"] - after_fee(p["amount"]), "decided": p["step"]})
            else:
                gross = value(p["amount"], open_)
                got = after_fee(gross)
                self.btc += got
                self.qty[p["asset"]] -= p["amount"]
                self.log.append({"step": k, "asset": p["asset"], "kind": "fill", "side": "sell",
                                 "price": open_, "qty": p["amount"], "btc": got,
                                 "fee": gross - got, "decided": p["step"]})
            self.trades += 1
        self.pending = []

    def score(self):
        curve = self.curve
        peak = curve[0]
        num, den = 1, 1
        for e in curve:
            if e > peak:
                peak = e
            if e * den < num * peak:
                num, den = e, peak
        final = curve[-1]
        return {"final": final, "keep_num": num, "keep_den": den,
                "score": (final * num) // den,
                "drawdown_ppm": ((den - num) * 1_000_000) // den,
                "trades": self.trades}


def run_bot(bot_path, steps):
    """Lockstep-run a bot subprocess; returns (decisions, stderr_bytes, returncode)."""
    proc = subprocess.Popen([sys.executable, "-P", "-s", bot_path],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    decisions = []
    try:
        for step in steps:
            for cd in step:
                proc.stdin.write((line_of(cd) + "\n").encode())
                proc.stdin.flush()
                raw = proc.stdout.readline()
                if not raw:
                    raise RuntimeError("bot exited early (EOF on stdout)")
                decisions.append(raw.decode("utf-8", "replace").rstrip("\r\n"))
        proc.stdin.close()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    err = proc.stderr.read() if proc.stderr else b""
    return decisions, err, proc.returncode


def summarize(tag, steps, decisions, engine=None):
    eng = engine or Ledger(UNIVERSE, steps)
    if engine is None:
        it = iter(decisions)
        eng.run(lambda k, cd: next(it))
    s = eng.score()
    rej = {}
    for e in eng.log:
        if e["kind"] == "rejected":
            rej[e["reason"]] = rej.get(e["reason"], 0) + 1
    print(f"[{tag}] lines={sum(len(s_) for s_ in steps)} steps={len(steps)} "
          f"score={s['score']} pBTC ({s['score']/1e12:.6f} BTC) "
          f"final={s['final']/1e12:.6f} BTC drawdown={s['drawdown_ppm']/1e4:.4f}% "
          f"trades={s['trades']} rejected={rej}")
    return s


def analyze(steps):
    """Practice-window return stats: per-asset 15m log-return mean/vol, 1-step autocorr, up/down counts."""
    print("=== practice window analysis (BTC-quoted closes) ===")
    for ai, asset in enumerate(UNIVERSE):
        closes = [st[ai]["c"] for st in steps if len(st) > ai]
        rets = [math.log(closes[i + 1] / closes[i]) for i in range(len(closes) - 1)]
        n = len(rets)
        mean = sum(rets) / n
        var = sum((r - mean) ** 2 for r in rets) / n
        sd = math.sqrt(var)
        ac1 = (sum((rets[i] - mean) * (rets[i + 1] - mean) for i in range(n - 1)) /
               sum((r - mean) ** 2 for r in rets))
        up = sum(1 for r in rets if r > 0)
        bodies = [math.log(st[ai]["c"] / st[ai]["o"]) for st in steps if len(st) > ai]
        bmean = sum(bodies) / len(bodies)
        print(f"{asset}: n={n} mean_ret={mean*100:+.4f}% sd={sd*100:.4f}% ac1={ac1:+.3f} "
              f"up={up}/{n} body_mean={bmean*100:+.4f}% total_move={math.exp(sum(rets))-1:+.2%} "
              f"first_close={closes[0]/1e12:.6f} last_close={closes[-1]/1e12:.6f} pBTC")
        nxt_up, nxt_dn = [], []
        for i in range(len(bodies) - 1):
            if bodies[i] > 0:
                nxt_up.append(rets[i])
            elif bodies[i] < 0:
                nxt_dn.append(rets[i])
        for name, arr in (("after up-body", nxt_up), ("after down-body", nxt_dn)):
            if arr:
                print(f"   {name}: n={len(arr)} mean_next_ret={sum(arr)/len(arr)*100:+.4f}% "
                      f"P(next>0)={sum(1 for r in arr if r>0)/len(arr):.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bot")
    ap.add_argument("--data", default="kit")
    ap.add_argument("--twice", action="store_true", help="run bot twice, check determinism")
    ap.add_argument("--analyze", action="store_true")
    args = ap.parse_args()
    steps = load_binance_steps(args.data.split(":", 1)[1]) if args.data.startswith("binance:") else load_kit_steps()
    if args.analyze:
        analyze(steps)
        return
    if not args.bot:
        ap.error("--bot required unless --analyze")
    d1, err1, rc1 = run_bot(args.bot, steps)
    if rc1 != 0 or err1:
        print(f"bot exit={rc1} stderr={err1[:500]!r}")
    s1 = summarize(os.path.basename(args.bot), steps, d1)
    if args.twice:
        d2, err2, rc2 = run_bot(args.bot, steps)
        print("determinism:", "IDENTICAL" if d1 == d2 else "MISMATCH — FAILS house determinism check")
        if d1 != d2:
            for i, (a, b) in enumerate(zip(d1, d2)):
                if a != b:
                    print("first diff line", i, a, b)
                    break


if __name__ == "__main__":
    main()
