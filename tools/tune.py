#!/usr/bin/env python3
"""Strategy tuner: sweep parameterized bots over the kit practice window + 6 real
Binance 15m windows, scored by the exact replica in tools/sim.py.
The winning logic is ported verbatim into main.py afterwards.
"""
import itertools, math, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from sim import (Ledger, UNIVERSE, load_kit_steps, load_binance_steps,
                 after_fee, value, PBTC, START, STEP_MS)

WINDOWS = [("kit-practice", None)] + [
    (f"bin-{n}", f"tools/data/{n}.csv") for n in
    ("w_practice_dec01", "w_dec04", "w_nov27", "w_nov24", "w_nov17", "w_nov10")]


def load_all():
    out = []
    for name, path in WINDOWS:
        steps = load_kit_steps() if path is None else load_binance_steps(path)
        out.append((name, steps))
    return out


class Mirror:
    """The bot's exact internal ledger mirror (same rules as LedgerEngine)."""

    def __init__(self):
        self.btc = START
        self.qty = {a: 0 for a in UNIVERSE}
        self.latest = {}
        self.pending = []  # (asset, side, amount, t_decided)
        self.equity_peak = START
        self.step_idx = -1
        self.last_t = None

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def note_step(self, t):
        if self.last_t is None or t != self.last_t:
            self.step_idx += 1
            self.last_t = t

    def apply_fill(self, cd):
        """A line for cd's asset arrived: pending orders decided exactly one step ago fill at this open."""
        still = []
        for (asset, side, amount, tdec) in self.pending:
            if asset == cd["asset"] and tdec == cd["t"] - STEP_MS:
                if side == "buy":
                    q = (after_fee(amount) * PBTC) // cd["o"]
                    if q > 0:
                        self.btc -= amount
                        self.qty[asset] += q
                else:
                    gross = value(amount, cd["o"])
                    self.btc += after_fee(gross)
                    self.qty[asset] -= amount
            else:
                still.append((asset, side, amount, tdec))
        self.pending = still

    def record(self, asset, side, amount, t):
        self.pending.append((asset, side, amount, t))


class Bot:
    """Parameterized strategy. decide(cd) -> '{"action":...}' string."""

    def __init__(self, p):
        self.p = p
        self.m = Mirror()
        self.hist = {a: [] for a in UNIVERSE}  # closes (ints)
        self.ema = {a: {} for a in UNIVERSE}   # (span) -> ema value (float)
        self.entry_price = {}   # asset -> fill open of current position (approx: open of fill candle)
        self.pos_since = {}
        self.cool_until = -1
        self.guard_pause_until = -1

    def _ema(self, asset, span, close):
        d = self.ema[asset]
        if span not in d:
            d[span] = float(close)
        else:
            k = 2.0 / (span + 1)
            d[span] = d[span] + k * (float(close) - d[span])
        return d[span]

    def decide(self, cd):
        p, m = self.p, self.m
        a, t, o, c = cd["asset"], cd["t"], cd["o"], cd["c"]
        m.note_step(t)
        m.apply_fill(cd)
        m.latest[a] = c
        self.hist[a].append(c)
        closes = self.hist[a]
        n = len(closes)
        eq = m.equity()
        if eq > m.equity_peak:
            m.equity_peak = eq
        held = m.qty[a] > 0
        # ---- signals ----
        f, s = p["fast"], p["slow"]
        ef = self._ema(a, f, c)
        es = self._ema(a, s, c)
        trend_up = ef > es
        trend_dn = ef < es
        # z-score vs slow SMA
        z = None
        if n >= s:
            win = closes[-s:]
            mu = sum(win) / len(win)
            sd = (sum((x - mu) ** 2 for x in win) / len(win)) ** 0.5 or 1.0
            z = (c - mu) / sd
        # drawdown guard: flatten everything, pause entries
        if p["guard"] and m.equity_peak > 0 and eq < m.equity_peak * (1 - p["guard"]):
            if held:
                want = (eq * 100) // 100
                q = (want * PBTC) // c
                if q > 0:
                    m.record(a, "sell", min(q, m.qty[a]), t)
                    return '{"action":"sell","pct":100}'
            self.guard_pause_until = m.step_idx + p["guard_cool"]
            return '{"action":"hold"}'
        if m.step_idx <= self.guard_pause_until:
            return '{"action":"hold"}'
        # trailing stop per position
        if held and p["trail"] and a in self.entry_price:
            if c < self.entry_price[a] * (1 - p["trail"]):
                m.record(a, "sell", m.qty[a], t)
                return '{"action":"sell","pct":100}'
        fam = p["fam"]
        if fam == "bh":
            # buy-and-hold: all-in on first step only (split across assets by maxpos)
            if m.step_idx == 0 and not held:
                pct = p["size"]
                want = (eq * pct) // 100
                waiting = sum(x[2] for x in m.pending if x[1] == "buy")
                if want <= m.btc - waiting:
                    m.record(a, "buy", want, t)
                    return '{"action":"buy","pct":%d}' % pct
            return '{"action":"hold"}'
        if fam == "trend":
            # maxpos=1: only enter the strongest trending asset; track via trend strength
            if not held and trend_up:
                if p["maxpos"] == 1:
                    # enter only if this asset is the strongest up-trending of the three
                    strengths = {}
                    for b in UNIVERSE:
                        if len(self.hist[b]) >= 2 and b in self.ema and f in self.ema[b] and s in self.ema[b]:
                            strengths[b] = self.ema[b][f] / self.ema[b][s] - 1
                    if strengths and max(strengths, key=strengths.get) != a:
                        return '{"action":"hold"}'
                    if strengths and strengths[a] <= 0:
                        return '{"action":"hold"}'
                pct = p["size"]
                want = (eq * pct) // 100
                waiting = sum(x[2] for x in m.pending if x[1] == "buy")
                if want <= m.btc - waiting:
                    m.record(a, "buy", want, t)
                    self.entry_price[a] = None  # filled next open; set on fill
                    return '{"action":"buy","pct":%d}' % pct
                return '{"action":"hold"}'
            if held and trend_dn:
                m.record(a, "sell", m.qty[a], t)
                return '{"action":"sell","pct":100}'
            return '{"action":"hold"}'
        if fam == "mr":
            if not held and z is not None and z < -p["z"]:
                pct = p["size"]
                want = (eq * pct) // 100
                waiting = sum(x[2] for x in m.pending if x[1] == "buy")
                if want <= m.btc - waiting:
                    m.record(a, "buy", want, t)
                    return '{"action":"buy","pct":%d}' % pct
                return '{"action":"hold"}'
            if held and z is not None and z > p["z"]:
                m.record(a, "sell", m.qty[a], t)
                return '{"action":"sell","pct":100}'
            return '{"action":"hold"}'
        if fam == "mom":
            # N-candle momentum: buy when close > close[N] ago, sell when below
            if n > p["look"]:
                if not held and c > closes[-1 - p["look"]]:
                    pct = p["size"]
                    want = (eq * pct) // 100
                    waiting = sum(x[2] for x in m.pending if x[1] == "buy")
                    if want <= m.btc - waiting:
                        m.record(a, "buy", want, t)
                        return '{"action":"buy","pct":%d}' % pct
                    return '{"action":"hold"}'
                if held and c < closes[-1 - p["look"]]:
                    m.record(a, "sell", m.qty[a], t)
                    return '{"action":"sell","pct":100}'
            return '{"action":"hold"}'
        return '{"action":"hold"}'

    # entry fill price tracking: called by runner after each step's fills
    def after_step(self, steps, k):
        # set entry_price from fills: mirror qty increases are visible; approximate with step k+1 open
        for a in UNIVERSE:
            if self.m.qty[a] > 0 and a not in self.entry_price:
                # position opened; use latest close as proxy (fill open is close to it)
                self.entry_price[a] = self.m.latest.get(a)
        for a in list(self.entry_price):
            if self.m.qty[a] == 0:
                del self.entry_price[a]


def run_strategy(p, steps):
    bot = Bot(p)
    decisions = []
    for k, step in enumerate(steps):
        for cd in step:
            decisions.append(bot.decide(cd))
        bot.after_step(steps, k)
    eng = Ledger(UNIVERSE, steps)
    it = iter(decisions)
    eng.run(lambda kk, cd: next(it))
    return eng.score(), eng


def evaluate(p, all_windows):
    res = {}
    for name, steps in all_windows:
        s, _ = run_strategy(p, steps)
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


BASE = {"fam": "trend", "fast": 6, "slow": 24, "size": 50, "maxpos": 3,
        "guard": 0.0, "guard_cool": 24, "trail": 0.0, "z": 1.0, "look": 12}


def show(tag, p, all_windows):
    r = evaluate(p, all_windows)
    print(f"{tag:38s} practice={r['practice']:.4f} mean={r['mean']:.4f} worst={r['worst']:.4f} "
          f"dd={r['mean_dd']:.2f}% trades={r['mean_trades']:.0f} | {r['per_window']}")
    return r


if __name__ == "__main__":
    all_windows = load_all()
    print("windows:", [n for n, _ in all_windows])
    # references
    show("hold (no trades)", {**BASE, "fam": "hold"}, all_windows)
    show("buy-hold all-in ETH-ish 100/3", {**BASE, "fam": "bh", "size": 33}, all_windows)
    show("momentum baseline mirror (buy20 up-body)", {**BASE, "fam": "mom", "look": 1, "size": 20}, all_windows)
    # trend sweeps
    for fast, slow in [(3, 12), (6, 24), (6, 48), (12, 48), (12, 96), (24, 96)]:
        for size in (33, 50, 100):
            for maxpos in (3, 1):
                show(f"trend EMA{fast}/{slow} size{size} maxpos{maxpos}",
                     {**BASE, "fast": fast, "slow": slow, "size": size, "maxpos": maxpos}, all_windows)
