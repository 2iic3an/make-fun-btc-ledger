#!/usr/bin/env python3
"""Round 3: mean-reversion extensions — EMA-based z (no warm-up), trend filter,
scale-in, deepest-z-only, asymmetric exits, longer windows, equity guard."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from tune import load_all, show, BASE
from sim import Ledger, UNIVERSE, after_fee, value, PBTC, START, STEP_MS
from tune import Mirror


class Bot3:
    def __init__(self, p):
        self.p = p
        self.m = Mirror()
        self.hist = {a: [] for a in UNIVERSE}
        self.ema = {a: {} for a in UNIVERSE}
        self.tier = {a: 0 for a in UNIVERSE}
        self.guard_pause_until = -1

    def _ema(self, asset, span, close):
        d = self.ema[asset]
        if span not in d:
            d[span] = float(close)
        else:
            k = 2.0 / (span + 1)
            d[span] = d[span] + k * (float(close) - d[span])
        return d[span]

    def _z(self, a, c):
        """z-score of close vs slow mean; EMA variant uses EMA + expanding std (min 24 obs)."""
        p = self.p
        closes = self.hist[a]
        if p["ema_z"]:
            mu = self._ema(a, p["slow"], c)
            win = closes[-p["slow"]:] if len(closes) >= 24 else closes
            if len(win) < 24:
                return None
            sd = (sum((x - mu) ** 2 for x in win) / len(win)) ** 0.5 or 1.0
            return (c - mu) / sd
        if len(closes) < p["slow"]:
            return None
        win = closes[-p["slow"]:]
        mu = sum(win) / len(win)
        sd = (sum((x - mu) ** 2 for x in win) / len(win)) ** 0.5 or 1.0
        return (c - mu) / sd

    def decide(self, cd):
        p, m = self.p, self.m
        a, t, o, c = cd["asset"], cd["t"], cd["o"], cd["c"]
        m.note_step(t)
        m.apply_fill(cd)
        m.latest[a] = c
        self.hist[a].append(c)
        eq = m.equity()
        if eq > m.equity_peak:
            m.equity_peak = eq
        held = m.qty[a] > 0
        z = self._z(a, c)
        if z is None:
            return '{"action":"hold"}'
        if p["guard"] and eq < m.equity_peak * (1 - p["guard"]):
            if held:
                m.record(a, "sell", m.qty[a], t)
                self.tier[a] = 0
                return '{"action":"sell","pct":100}'
            self.guard_pause_until = m.step_idx + p["guard_cool"]
            return '{"action":"hold"}'
        if m.step_idx <= self.guard_pause_until:
            return '{"action":"hold"}'
        # trend filter: long trend must be up (EMA12 > EMA48)
        if p["trend_filter"]:
            if self._ema(a, 12, c) <= self._ema(a, 48, c):
                # downtrend: exit if holding, never enter
                if held:
                    m.record(a, "sell", m.qty[a], t)
                    self.tier[a] = 0
                    return '{"action":"sell","pct":100}'
                return '{"action":"hold"}'
        if not held and z < -p["z_in"]:
            if p["maxpos"] == 1:
                # only the deepest-z asset may enter; compute z for all three
                zs = {}
                for b in UNIVERSE:
                    if len(self.hist[b]) >= 1:
                        zb = self._z(b, self.hist[b][-1])
                        if zb is not None:
                            zs[b] = zb
                if zs and min(zs, key=zs.get) != a:
                    return '{"action":"hold"}'
            pct = p["size"]
            want = (eq * pct) // 100
            waiting = sum(x[2] for x in m.pending if x[1] == "buy")
            if want <= m.btc - waiting:
                m.record(a, "buy", want, t)
                self.tier[a] = 1
                return '{"action":"buy","pct":%d}' % pct
            return '{"action":"hold"}'
        if held and p["scale_in"] and self.tier[a] == 1 and z < -(p["z_in"] + 1.0):
            # second tier: add the same size again (position value check via equity share)
            pos_val = value(m.qty[a], c)
            if pos_val < eq * 50 // 100:
                pct = p["size"]
                want = (eq * pct) // 100
                waiting = sum(x[2] for x in m.pending if x[1] == "buy")
                if want <= m.btc - waiting:
                    m.record(a, "buy", want, t)
                    self.tier[a] = 2
                    return '{"action":"buy","pct":%d}' % pct
            return '{"action":"hold"}'
        if held and z > p["z_out"]:
            m.record(a, "sell", m.qty[a], t)
            self.tier[a] = 0
            return '{"action":"sell","pct":100}'
        return '{"action":"hold"}'


def run3(p, steps):
    bot = Bot3(p)
    decisions = []
    for step in steps:
        for cd in step:
            decisions.append(bot.decide(cd))
    eng = Ledger(UNIVERSE, steps)
    it = iter(decisions)
    eng.run(lambda kk, cd: next(it))
    return eng.score(), eng


def evaluate3(p, all_windows):
    res = {}
    for name, steps in all_windows:
        s, _ = run3(p, steps)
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


def show3(tag, p, all_windows):
    r = evaluate3(p, all_windows)
    print(f"{tag:44s} practice={r['practice']:.4f} mean={r['mean']:.4f} worst={r['worst']:.4f} "
          f"dd={r['mean_dd']:.2f}% trades={r['mean_trades']:.0f} | {r['per_window']}")
    return r


B3 = {"slow": 96, "z_in": 2.0, "z_out": 2.0, "size": 33, "ema_z": False,
      "trend_filter": False, "scale_in": False, "maxpos": 3,
      "guard": 0.0, "guard_cool": 24}

if __name__ == "__main__":
    all_windows = load_all()
    print("--- baseline re-check (SMA96 z2 size33) ---")
    show3("mrx SMA96 z2/z2 size33", {**B3}, all_windows)
    print("--- EMA-z (no warm-up) ---")
    for slow in (48, 96):
        for z in (1.5, 2.0, 2.5):
            for size in (20, 33):
                show3(f"mrx EMA{slow} z{z} size{size}",
                      {**B3, "ema_z": True, "slow": slow, "z_in": z, "z_out": z, "size": size}, all_windows)
    print("--- asymmetric exits (sell earlier) ---")
    for z_out in (0.0, 0.5, 1.0):
        show3(f"mrx SMA96 z2/z{float(z_out)} size33",
              {**B3, "z_out": z_out}, all_windows)
        show3(f"mrx SMA96 z2/z{float(z_out)} size20",
              {**B3, "z_out": z_out, "size": 20}, all_windows)
    print("--- trend filter (dip only in uptrend) ---")
    for z in (1.5, 2.0):
        show3(f"mrx SMA96 z{z} size33 trendfilt",
              {**B3, "z_in": z, "z_out": z, "trend_filter": True}, all_windows)
    print("--- scale-in ---")
    show3("mrx SMA96 z2 size20 scale-in",
          {**B3, "size": 20, "scale_in": True}, all_windows)
    show3("mrx SMA96 z1.5 size20 scale-in",
          {**B3, "z_in": 1.5, "z_out": 1.5, "size": 20, "scale_in": True}, all_windows)
    print("--- deepest-z only (maxpos1) ---")
    show3("mrx SMA96 z2 size33 maxpos1",
          {**B3, "maxpos": 1}, all_windows)
    show3("mrx SMA96 z2 size50 maxpos1",
          {**B3, "size": 50, "maxpos": 1}, all_windows)
    print("--- longer windows ---")
    for slow in (144, 192):
        show3(f"mrx SMA{slow} z2 size33",
              {**B3, "slow": slow}, all_windows)
    print("--- guard on MR ---")
    show3("mrx SMA96 z2 size33 guard0.005",
          {**B3, "guard": 0.005}, all_windows)
    show3("mrx SMA96 z2 size33 guard0.01",
          {**B3, "guard": 0.01}, all_windows)
