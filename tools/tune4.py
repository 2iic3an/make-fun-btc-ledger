#!/usr/bin/env python3
"""Round 4: MR with profit-target/stop exits + trend-rider sleeve + guard combos."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from tune import load_all
from tune3 import show3, evaluate3
from sim import Ledger, UNIVERSE, after_fee, value, PBTC, START, STEP_MS
from tune import Mirror


class Bot4:
    def __init__(self, p):
        self.p = p
        self.m = Mirror()
        self.hist = {a: [] for a in UNIVERSE}
        self.ema = {a: {} for a in UNIVERSE}
        self.entry = {}      # asset -> (qty-weighted avg fill open, qty)
        self.high_since = {} # asset -> highest close since entry
        self.tier = {a: 0 for a in UNIVERSE}
        self.guard_pause_until = -1
        self.rider = {}      # asset -> True if position is a rider (trend) position

    def _ema(self, asset, span, close):
        d = self.ema[asset]
        if span not in d:
            d[span] = float(close)
        else:
            k = 2.0 / (span + 1)
            d[span] = d[span] + k * (float(close) - d[span])
        return d[span]

    def _z(self, a, c):
        p = self.p
        closes = self.hist[a]
        if len(closes) < p["slow"]:
            return None
        win = closes[-p["slow"]:]
        mu = sum(win) / len(win)
        sd = (sum((x - mu) ** 2 for x in win) / len(win)) ** 0.5 or 1.0
        return (c - mu) / sd

    def _sma(self, a, n):
        closes = self.hist[a]
        if len(closes) < n:
            return None
        return sum(closes[-n:]) / n

    def _exit(self, a, t, why):
        m = self.m
        m.record(a, "sell", m.qty[a], t)
        self.tier[a] = 0
        self.entry.pop(a, None)
        self.high_since.pop(a, None)
        self.rider.pop(a, None)
        return '{"action":"sell","pct":100}'

    def decide(self, cd):
        p, m = self.p, self.m
        a, t, o, c = cd["asset"], cd["t"], cd["o"], cd["c"]
        m.note_step(t)
        q_before = m.qty[a]
        m.apply_fill(cd)
        m.latest[a] = c
        self.hist[a].append(c)
        # track fill: qty increased -> entry fill at this candle's open
        if m.qty[a] > q_before:
            add = m.qty[a] - q_before
            if a in self.entry:
                old_px, old_q = self.entry[a]
                self.entry[a] = ((old_px * old_q + o * add) // (old_q + add), old_q + add)
            else:
                self.entry[a] = (o, add)
            self.high_since[a] = max(self.high_since.get(a, 0), c)
        if a in self.high_since and c > self.high_since[a]:
            self.high_since[a] = c
        eq = m.equity()
        if eq > m.equity_peak:
            m.equity_peak = eq
        held = m.qty[a] > 0
        z = self._z(a, c)
        # guard
        if p["guard"] and eq < m.equity_peak * (1 - p["guard"]):
            if held:
                return self._exit(a, t, "guard")
            self.guard_pause_until = m.step_idx + p["guard_cool"]
            return '{"action":"hold"}'
        if m.step_idx <= self.guard_pause_until:
            return '{"action":"hold"}'
        if held:
            # profit target / stop on entry fill price
            if a in self.entry and (p["profit"] or p["stop"]):
                px = self.entry[a][0]
                if p["profit"] and c >= px * (1 + p["profit"]):
                    return self._exit(a, t, "profit")
                if p["stop"] and c <= px * (1 - p["stop"]):
                    return self._exit(a, t, "stop")
            # rider trailing stop
            if self.rider.get(a) and p["rider_trail"]:
                if c < self.high_since.get(a, c) * (1 - p["rider_trail"]):
                    return self._exit(a, t, "rider-trail")
            # MR exit on z
            if z is not None and not self.rider.get(a) and z > p["z_out"]:
                return self._exit(a, t, "z-out")
            # rider exit on trend flip
            if self.rider.get(a):
                sma48 = self._sma(a, 48)
                if sma48 is not None and c < sma48:
                    return self._exit(a, t, "rider-flip")
            return '{"action":"hold"}'
        # ---- entries (flat) ----
        # MR dip entry
        if p["mr_size"] and z is not None and z < -p["z_in"]:
            pct = p["mr_size"]
            want = (eq * pct) // 100
            waiting = sum(x[2] for x in m.pending if x[1] == "buy")
            if want <= m.btc - waiting:
                m.record(a, "buy", want, t)
                self.tier[a] = 1
                return '{"action":"buy","pct":%d}' % pct
            return '{"action":"hold"}'
        # trend rider entry: strong uptrend, only strongest asset, one rider at a time
        if p["rider_size"]:
            if any(self.rider.values()):
                return '{"action":"hold"}'
            sma48 = self._sma(a, 48)
            if sma48 is None:
                return '{"action":"hold"}'
            e12 = self._ema(a, 12, c)
            e48 = self._ema(a, 48, c)
            lo48 = min(self.hist[a][-48:])
            if c > sma48 and e12 > e48 and c > lo48 * 1.02:
                # strongest of the three?
                strengths = {}
                for b in UNIVERSE:
                    sb = self._sma(b, 48)
                    if sb is not None and len(self.hist[b]) >= 48:
                        strengths[b] = self.hist[b][-1] / sb - 1
                if strengths and max(strengths, key=strengths.get) != a:
                    return '{"action":"hold"}'
                pct = p["rider_size"]
                want = (eq * pct) // 100
                waiting = sum(x[2] for x in m.pending if x[1] == "buy")
                if want <= m.btc - waiting:
                    m.record(a, "buy", want, t)
                    self.rider[a] = True
                    return '{"action":"buy","pct":%d}' % pct
        return '{"action":"hold"}'


def run4(p, steps):
    bot = Bot4(p)
    decisions = []
    for step in steps:
        for cd in step:
            decisions.append(bot.decide(cd))
    eng = Ledger(UNIVERSE, steps)
    it = iter(decisions)
    eng.run(lambda kk, cd: next(it))
    return eng.score(), eng


def evaluate4(p, all_windows):
    res = {}
    for name, steps in all_windows:
        s, _ = run4(p, steps)
        res[name] = s
    scores = [v["score"] / 1e12 for v in res.values()]
    return {
        "practice": res["kit-practice"]["score"] / 1e12,
        "mean": sum(scores) / len(scores),
        "worst": min(scores),
        "mean_dd": sum(v["drawdown_ppm"] for v in res.values()) / len(res) / 1e4,
        "mean_trades": sum(v["trades"] for v in res.values()) / len(res),
        "per_window": {k: round(v["score"] / 1e12, 4) for k, v in res.items()},
    }


def show4(tag, p, all_windows):
    r = evaluate4(p, all_windows)
    print(f"{tag:46s} practice={r['practice']:.4f} mean={r['mean']:.4f} worst={r['worst']:.4f} "
          f"dd={r['mean_dd']:.2f}% trades={r['mean_trades']:.0f} | {r['per_window']}")
    return r


B4 = {"slow": 96, "z_in": 2.0, "z_out": 1.0, "mr_size": 33,
      "profit": 0.0, "stop": 0.0,
      "rider_size": 0, "rider_trail": 0.015,
      "guard": 0.0, "guard_cool": 24}

if __name__ == "__main__":
    all_windows = load_all()
    print("--- MR + profit/stop ---")
    for profit, stop in [(0.008, 0.01), (0.015, 0.01), (0.015, 0.02), (0.03, 0.015)]:
        show4(f"MR z2/z1 size33 profit{profit} stop{stop}",
              {**B4, "profit": profit, "stop": stop}, all_windows)
    print("--- rider alone ---")
    for trail in (0.01, 0.015, 0.03):
        for size in (33, 50):
            show4(f"rider size{size} trail{trail}",
                  {**B4, "mr_size": 0, "rider_size": size, "rider_trail": trail}, all_windows)
    print("--- hybrid MR + rider ---")
    for rsize, trail in [(33, 0.015), (50, 0.015), (33, 0.03)]:
        show4(f"MR33 + rider{rsize} trail{trail}",
              {**B4, "rider_size": rsize, "rider_trail": trail}, all_windows)
        show4(f"MR20 + rider{rsize} trail{trail}",
              {**B4, "mr_size": 20, "rider_size": rsize, "rider_trail": trail}, all_windows)
    print("--- hybrid + guard ---")
    for guard in (0.005, 0.01):
        show4(f"MR33 + rider33 trail0.015 guard{guard}",
              {**B4, "rider_size": 33, "rider_trail": 0.015, "guard": guard}, all_windows)
