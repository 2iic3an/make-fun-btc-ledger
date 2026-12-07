# make-fun-btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/2iic3an/make-fun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/2iic3an/make-fun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A deep mean-reversion bot for make.fun's "BTC Ledger" bounty: it starts with 1
BTC of paper money, trades ETH, SOL and RAY against BTC on 15-minute candles,
and is scored on the BTC it keeps times one minus its worst drawdown. It buys
33% of total holdings when a close sits more than 2.0 standard deviations
below its 96-candle mean, sells the whole position past +2.5, and otherwise
holds in BTC. Backtest on the house practice window: score 1.0243 BTC, final
1.0307 BTC, worst drawdown 0.61%, 6 trades. See STRATEGY.md for the full
write-up, evidence and rejected alternatives.

## Run it

```sh
python3 -P -s main.py
```

The bot reads one JSON candle line per asset per step on stdin and writes
exactly one decision line (`{"action":"hold"}` / `{"action":"buy","pct":N}` /
`{"action":"sell","pct":N}`) per line on stdout. Standard library only,
deterministic, no network. Local backtest harness in `tools/` (`sim.py` is an
exact replica of the house replay; `tune*.py` are the strategy sweeps).

---

<sub>Entered on [make.fun](https://make.fun/?ref=9bwdhkc7&utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
