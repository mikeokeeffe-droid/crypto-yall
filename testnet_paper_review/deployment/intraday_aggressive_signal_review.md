# Intraday and Aggressive public Testnet signal review

The commissioned Daily SOL service remains exactly as installed. Nothing
here starts/stops/changes its timers, journal, signer, or monitor. In
particular, that monitor expects exclusive account-wide position/order
ownership. A second sender on the same account would be unsafe even if
it had a different API agent. A separate Testnet trading account or
new independently reviewed multi-bot coordination would be needed.

This is the next keyless strategy research boundary for both original bots:
the repository's version-pinned Intraday oscillator (1h, +/-0.5, 2 ATR)
and Aggressive oscillator (30m, +/-0.25, 1.5 ATR). The original models use
1000h lookback. The eight original symbols are retained, and the original
asset profile permits shorts only in BTC/ETH. No Daily signal or legacy
leverage settings have been changed. The actual original indicator and
strategy functions are used, not rewritten; the original profiles are
extracted as pinned literals and the old executors/data loader are hashed
but never imported. An Aggressive pyramid flag is only a model output;
the original executor also requires an already profitable owned position.
No adds, shorts, holds, or entries have any send or close permission here.

The original loader used production public candles. This review deliberately
uses the Testnet public candleSnapshot /info route instead; Testnet and
production data may differ. The exact contiguous 1000h of fully completed
UTC bars is required (1000 hourly or 2000 half-hourly bars); missing,
stale, duplicate, malformed or gapped history yields a per-market HOLD,
not a fabricated flat signal. No interpolation or partial/unfinished
candle is used. It is intentionally stricter than the legacy loader.
Sparse Testnet data may prevent any verified candidate. The scanner
returns only observations and explicit holds. It never loads wallet keys,
reads user positions, uses an SDK exchange client, sends orders or alters
the existing state. It has no timer in this candidate.

Local tests use deterministic OHLCV history, strict validation/HTTP fixtures
and the actual pinned numerical strategy code. They do not prove current
Testnet data availability, exchange execution, protection or profitability.
Next: stage read-only on the VPS (separate root-owned path, no new signing
credential), verify the actual installed model runtime against the full
nine-test module, and probe Testnet SOL using both intervals before expanding
to the other original markets. If complete Testnet history is unavailable,
choose between waiting for data and separately reviewing the original
public reference feed with execution still restricted to virtual funds.
