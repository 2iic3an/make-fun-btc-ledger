#!/usr/bin/env python3
"""Round 6 (final): time-stop + z-scaled sizing on the MR winner."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from tune import load_all
from tune3 import show3, B3, run3
from tune3 import Bot3
from sim import Ledger, UNIVERSE


class Bot6(Bot3):
    def __init__(self, p):
        super().__init__(p)
        self.entry_step = {}

    def decide(self, cd):
        p, m = self.p, self.m
        a, t = cd["asset"], cd["t"]
        q_before = m.qty[a]
        out = super().decide(cd)
        # track entry step / time-stop exit
        if m.qty[a] > q_before and a not in self.entry_step:
            self.entry_step[a] = m.step_idx
        if m.qty[a] == 0:
            self.entry_step.pop(a, None)
        # time-stop: exit if held longer than max_hold steps (checked after super's decision;
        # if super already sold, qty is 0 and nothing happens — but pending sell also leaves qty>0
        # until fill; only act when no pending sell for this asset)
        if (p["max_hold"] and a in self.entry_step
                and m.step_idx - self.entry_step[a] >= p["max_hold"]
                and not any(x[0] == a and x[1] == "sell" for x in m.pending)
                and out == '{"action":"hold"}'):
            m.record(a, "sell", m.qty[a], t)
            return '{"action":"sell","pct":100}'
        return out


def run6(p, steps):
    bot = Bot6(p)
    decisions = []
    for step in steps:
        for cd in step:
            decisions.append(bot.decide(cd))
    eng = Ledger(UNIVERSE, steps)
    it = iter(decisions)
    eng.run(lambda kk, cd: next(it))
    return eng.score(), eng


def evaluate6(p, all_windows):
    res = {}
    for name, steps in all_windows:
        s, _ = run6(p, steps)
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


def show6(tag, p, all_windows):
    r = evaluate6(p, all_windows)
    print(f"{tag:44s} practice={r['practice']:.4f} mean={r['mean']:.4f} worst={r['worst']:.4f} "
          f"dd={r['mean_dd']:.2f}% trades={r['mean_trades']:.0f} | {r['per_window']}")
    return r


B6 = {**B3, "z_in": 2.0, "z_out": 2.5, "size": 33, "max_hold": 0}

if __name__ == "__main__":
    all_windows = load_all()
    show6("WINNER re-check SMA96 z2/z2.5 size33", {**B6}, all_windows)
    for mh in (24, 48, 96):
        show6(f"winner + max_hold {mh} steps", {**B6, "max_hold": mh}, all_windows)
