#!/usr/bin/env python3
"""Round 5: fine grid around the MR winner + scale-in + per-asset check."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from tune import load_all
from tune3 import show3, evaluate3, B3, run3
from sim import Ledger, UNIVERSE

if __name__ == "__main__":
    all_windows = load_all()
    results = []
    for slow in (72, 96, 120):
        for z_in in (1.8, 2.0, 2.2):
            for z_out in (1.5, 2.0, 2.5):
                for size in (25, 33, 40):
                    p = {**B3, "slow": slow, "z_in": z_in, "z_out": z_out, "size": size}
                    r = evaluate3(p, all_windows)
                    results.append((r["mean"], r["worst"], r["practice"], slow, z_in, z_out, size, r))
    results.sort(reverse=True)
    print("=== top 12 by mean ===")
    for mean, worst, prac, slow, zin, zout, size, r in results[:12]:
        print(f"SMA{slow} z{zin}/z{zout} size{size}: mean={mean:.4f} worst={worst:.4f} practice={prac:.4f} "
              f"dd={r['mean_dd']:.2f}% trades={r['mean_trades']:.0f}")
    print("=== top 6 by worst ===")
    for mean, worst, prac, slow, zin, zout, size, r in sorted(results, key=lambda x: -x[1])[:6]:
        print(f"SMA{slow} z{zin}/z{zout} size{size}: mean={mean:.4f} worst={worst:.4f} practice={prac:.4f} "
              f"dd={r['mean_dd']:.2f}% trades={r['mean_trades']:.0f}")
    print("=== scale-in on the winner ===")
    show3("SMA96 z2/z2 size25 scale-in", {**B3, "size": 25, "scale_in": True}, all_windows)
    show3("SMA96 z2/z2 size33 scale-in", {**B3, "size": 33, "scale_in": True}, all_windows)
    show3("SMA96 z2/z1 size33 scale-in", {**B3, "z_out": 1.0, "size": 33, "scale_in": True}, all_windows)
    print("=== per-asset: MR on subsets (winner config) ===")
    import tune3
    # monkeypatch universe for a run: emulate by zeroing other assets' signals is complex;
    # instead report per-asset trade counts from the ledger log of the winner run.
    name, steps = all_windows[0]
    s, eng = run3({**B3}, steps)
    from collections import Counter
    fills = Counter()
    for e in eng.log:
        if e["kind"] == "fill":
            fills[(e["asset"], e["side"])] += 1
    print("kit-practice fills by asset/side:", dict(fills))
    print("score:", s)
