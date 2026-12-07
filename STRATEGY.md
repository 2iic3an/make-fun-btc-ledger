# STRATEGY.md — BTC Ledger bot: deep mean-reversion

## What the bot does

The bot trades ETH, SOL and RAY against BTC on 15-minute candles, starting
with 1 BTC of paper money. It is a **deep mean-reversion** bot:

- For each asset it keeps the last **96 closes** (24 hours) and computes their
  mean and (population) standard deviation, in pBTC, as integers for the
  closes and floats only for the z-score itself.
- **Buy** 33% of total holdings when the close is more than **2.0 standard
  deviations below** the 96-candle mean and the bot holds none of that asset.
- **Sell** the whole position when the close is later more than **2.5 standard
  deviations above** the mean.
- Otherwise **hold**. No trend chasing, no leverage, no averaging down, no
  profit targets, no stops, no equity guard. The bot is flat in BTC most of
  the time and only trades rare deep dislocations — about 5 filled trades per
  72-hour window in backtests.

## Why mean-reversion, and why these numbers

15-minute alt/BTC returns mean-revert. Measured on the house practice window
(Dec 1–4, 2026) and six further real 72-hour windows of Binance 15-minute
candles (Nov 10 – Dec 7, 2026), the 1-step autocorrelation of log returns is
negative for ETH (−0.13 / −0.07) and SOL (−0.16 / −0.12) and near zero for RAY
(+0.08 / +0.10). After a down candle the next candle averages +0.04–0.06%,
after an up candle about +0.01%. The house momentum baseline (buy 20% on an
up candle, sell on a down candle) loses badly on every window: final
0.79 BTC, 21% drawdown, score 0.62 on the practice window — 440 trades of
0.3% fees each, buying high and selling low into mean reversion.

Every trend system tested (EMA crossovers 3/12 through 24/96, Donchian
lookbacks 4–48, trend riders with trailing stops, equity drawdown guards)
scored below 1.0 on average across the seven windows: entries lag the move,
exits lag the reversal, and fees eat the rest. Mean reversion is the only
family that beats holding BTC on average, and only at deep thresholds: the
edge is small per trade, so the bot waits for z < −2 (a roughly 1-in-40
candle) and lets the reversion run to z > +2.5 before exiting.

Parameters were swept on a grid (lookback 72/96/120/144/192, z-in 1.8–2.2,
z-out 1.5–2.5, size 25–40) and sit on a plateau, not a knife edge: the
neighbours of the chosen values all score within ~0.003 of it. Chosen:
lookback 96, z-in 2.0, z-out 2.5, size 33%.

## Sizing and the internal ledger

Buys are 33% of **total holdings** E (BTC balance + every position at its
latest close), the same definition the replay uses. The bot mirrors the
replay's ledger exactly — same integer arithmetic, same fill rule (an order
fills at the asset's next candle open, 0.3% fee), same pending-order
accounting — so a buy is only decided when the replay would accept it
(`want <= BTC balance − waiting buys`). A sell of 100% always closes the
whole position. No order is ever rejected in backtests (0 rejections on all
seven windows). The mirror also expires pending orders whose asset had no
candle at the next step, exactly as the replay rejects them.

## Drawdown, and why the score rewards this shape

Score = final BTC × (1 − worst drawdown), with drawdown read on the equity
curve at each step's closes. Being flat in BTC caps the drawdown at whatever
the open positions lose: with 33% sizing and quick reversions, mean worst
drawdown is 0.84% across the seven windows (practice window: 0.61%). The
bot gives up the big trend wins a buy-and-hold would catch in a strong
up-window (buy-and-hold scored 1.054 on the practice window but 0.994 on
average and 0.938 worst across the seven), in exchange for never giving back
much in a down-window.

## Backtest results (exact house-engine replica, `tools/sim.py`)

| Window | Score (BTC) | Final BTC | Worst DD | Trades |
|---|---|---|---|---|
| Practice (kit, Dec 1–4) | **1.0243** | 1.0307 | 0.61% | 6 |
| Binance Dec 1–4 | 1.0221 | 1.0280 | 0.57% | 6 |
| Binance Dec 4–7 | 1.0049 | 1.0187 | 1.36% | 3 |
| Binance Nov 27–30 | 0.9866 | 0.9962 | 0.96% | 4 |
| Binance Nov 24–27 | 1.0123 | 1.0176 | 0.53% | 6 |
| Binance Nov 17–20 | 1.0098 | 1.0135 | 0.36% | 5 |
| Binance Nov 10–13 | 0.9890 | 1.0039 | 1.48% | 4 |
| **Mean** | **1.0070** | | **0.84%** | **~5** |

The Binance windows are real 15-minute klines (ETHBTC, SOLBTC direct;
RAY via RAYUSDT/BTCUSDT), BTC-quoted with the same integer arithmetic as
the house dataset, and they track the kit practice window closely
(ETH +9.4% vs +9.5% over Dec 1–4). Two runs of the bot give byte-identical
decisions (verified with `sim.py --twice`).

## What was tried and rejected

- House momentum baseline and 1-candle momentum: score ~0.62, fee bleed.
- EMA trend crossovers (3/12 … 24/96), Donchian breakouts (4–48): mean < 1.0.
- Trend-rider sleeve with trailing stops, profit targets / stop-losses on the
  mean-reversion entries, scale-in averaging down, equity drawdown guards,
  EMA-based z-scores, trend filters, time stops: all worse or neutral on the
  seven-window mean, so none of them ship.
- Buy-and-hold (33% each asset): best on the practice window (1.054) but
  mean 0.994 / worst 0.938 across windows — too regime-dependent.

## Limits

- The bot needs 96 candles of history per asset before its first signal, so
  it cannot trade the first 24 hours of the window.
- It cannot short: in a falling market its best move is to stay flat in BTC.
- It is a 72-hour-window bot: the edge is a handful of dislocations per
  window, not a high-frequency system.
- Deterministic and offline: no randomness, no clock, no network, standard
  library only; the same candles always give the same decisions.
