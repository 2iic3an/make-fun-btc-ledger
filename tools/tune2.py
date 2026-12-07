#!/usr/bin/env python3
"""Round 2: mean-reversion, trailing stops, drawdown guards, Donchian, dip-in-uptrend."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from tune import BASE, show, load_all

if __name__ == "__main__":
    all_windows = load_all()
    # mean reversion: buy z<-Z, sell z>+Z (z vs slow SMA)
    for slow in (24, 48, 96):
        for z in (0.75, 1.0, 1.5, 2.0):
            for size in (20, 33, 50):
                show(f"mr SMA{slow} z{z} size{size}",
                     {**BASE, "fam": "mr", "slow": slow, "z": z, "size": size}, all_windows)
    # trend + trailing stop
    for trail in (0.005, 0.01, 0.02):
        for fast, slow in [(12, 48), (24, 96)]:
            for size in (33, 50):
                show(f"trend EMA{fast}/{slow} size{size} trail{trail}",
                     {**BASE, "fast": fast, "slow": slow, "size": size, "maxpos": 1,
                      "trail": trail}, all_windows)
    # trend + drawdown guard
    for guard in (0.005, 0.01, 0.02):
        for cool in (12, 48):
            show(f"trend EMA12/48 size33 guard{guard} cool{cool}",
                 {**BASE, "fast": 12, "slow": 48, "size": 33, "maxpos": 1,
                  "guard": guard, "guard_cool": cool}, all_windows)
    # momentum lookback sweep (Donchian-style)
    for look in (4, 8, 12, 24, 48):
        for size in (33, 50):
            show(f"mom look{look} size{size}",
                 {**BASE, "fam": "mom", "look": look, "size": size}, all_windows)
