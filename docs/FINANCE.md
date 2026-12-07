# Finance mode

Reelix turns a local market-data backtest into a Short. The rule is that a viewer should be
able to trust every number on screen, and see the failures, not just the wins.

## Data

Read-only MetaTrader-style daily text files under
`D:\data-stocks-read-only-not-delete-anything`:

```
<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>
AADR.US,D,20100721,000000,21.7935,21.7935,21.4475,21.4475,48366.47,0
```

- `US -TXT-FORMATE` - US stocks and ETFs
- `WORLD-TXT-FORMATE` - world indices, bonds, ...
- `macroTXT-FORMATE` - macro series (rates, CPI, ...)

The TICKER column is authoritative. Reelix never writes to this directory; only the cache
inside the project is written.

## Strategies

A strategy is a rule that produces a target position (0 or 1) from past bars only:
`sma_cross`, `ema_cross`, `rsi_reversion`, `momentum`, `breakout`. Parameters come from a
`StrategySpec` default and can be overridden. Buy-and-hold is always the benchmark.

## Backtest rules

1. **Causality:** the position decided on bar *i* is entered at the **open of bar i+1**.
   Rolling windows are trailing; nothing is centered or normalized with future data.
2. **Costs:** `(commission_bps + slippage_bps) / 10000` of traded notional on every change.
3. **Equity:** starts at 1.0, marked to market daily, compounding gap and intraday moves.
4. **Out-of-sample:** the first 70% of bars are in-sample, the last 30% are held out and
   evaluated with the same parameters, starting flat. Both numbers are reported.
5. **Benchmark:** buy-and-hold over the same window, with the same start.

## The no-look-ahead proof

`brain/tests/test_finance.py` contains a future-perturbation test: it picks a cutoff `k`,
multiplies every bar after `k` by a large factor, reruns the backtest, and asserts

- every trade entered before `k` is identical, and
- `equity[:k]` is unchanged within `1e-9`.

If any strategy peeked at the future, this test would fail. It runs for all five
strategies.

## Metrics

`total_return`, `cagr`, `volatility`, `sharpe`, `sortino`, `max_drawdown`, `calmar`,
`win_rate`, `profit_factor`, `trades`, `exposure`, `benchmark_return`, `excess_return`,
`oos_return`, `var95`, `cvar95`. Sharpe/Sortino use a configurable risk-free rate
(default 0). Annualization uses 252 trading days.

## Video topics

- strategy teardown (how the rule works, with the equity curve)
- best out-of-sample candidate from a screen
- why a popular strategy fails
- market recap from indices/bonds/macro
- one metric explained with a visual example

Every finance Short ends with **"Not financial advice."**

## Known limitations

- The data dump has survivorship bias (only symbols that exist in the dump).
- Some files are empty or header-only; these yield an empty frame, not a crash.
- Macro series can be zero/negative; price-relative strategies are not meaningful there
  and Reelix says so rather than pretending.
- Daily bars only - no intraday fills, no order-book slippage model.
