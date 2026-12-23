# Aggressive-only virtual Testnet pilot — core review, HOLD

Account handoff: the owner chose Aggressive only, after sub-account creation
was rejected by the exchange volume gate. The Dec 23 screenshot shows the
Daily model and sender timers inactive, the existing independent monitor active,
and successive `FLAT_VERIFIED` receipts with no incident. This is historical
evidence, not a fresh admission receipt. No new wallet or Mainnet use.

## Deliberate pilot bounds

- Exact original Aggressive 30-minute oscillator model, 1000 hours of contiguous
  completed Testnet candles. Strict new 0->1 BUY only. No hold-sync/re-entry
  from an old long, no SOL shorts, no pyramiding, and no Intraday execution.
- One SOL long, isolated 1x, the previously tested 12–20 mock-USDC bracket
  transport. The fixed protective take-profit/stop percentages are additional
  pilot rules, not the original Aggressive strategy's ATR stop. The original
  model's ATR and oscillator exits still drive the completed-bar model exit.
  The bounded reduce-only IOC exit is quote-bound, not a timed exit.
- Separate Aggressive append-only lifecycle, transport ledger, signal identity,
  monitor database and eventual service credentials. None of the installed
  Daily files or directories are edited. The duplicated, strategy-specific
  candidate modules intentionally preserve the reviewed transport invariants;
  no runtime monkeypatch or Daily-signal translation. Common lower-level
  SOL bracket/public-fill validators remain shared. Future maintenance should
  consolidate the shared implementation only with full regression checks.
- No retry after an unknown order, incomplete ACK, missing bracket or manual
  intervention. Both protective children, exact ACK and independent account
  evidence are required. Prior exit evidence is corroborated by two fill
  histories and flat snapshots; the weaker fixture-only terminal path has been
  removed. No same completed 30-minute candle re-entry after exit.
- A stop/TP/IOC can fail in a thin Testnet book. Alert/manual inspection remain
  required for uncertain results; no automatic rescue or real funds.

## Before actual commissioning

This is a held candidate. The model reader is keyless; operational model/sender
handoff, dedicated timers, root-pinned manifests, assignments and credential
mounts still require a separately reviewed release. Do not flip hold constants,
run a prior supervised sender, or reuse Daily journal/monitor receipts.

1. Recheck both Daily send-capable timers disabled/inactive and services idle,
   older senders held, and the original Daily journal IDLE, with no unresolved
   Daily transport claims and a fresh account-wide flat observation. Preserve
   all original journals and incidents. Recheck these constraints at activation;
   fence Daily senders against concurrent execution and restart.
2. Install a distinct root-owned Aggressive release and keyless receipt
   boundary. Verify the pinned existing SDK locally on the server. Bind the new
   ledger's first nonce above the previous Daily ledger's highest nonce if
   present; never reset/overwrite the prior ledger or reveal the key. Authorize
   only the original Testnet API agent, on the one existing Testnet account.
3. Commission a separate independent Aggressive monitor with a distinct
   Healthchecks check (not the legacy, V2, or Daily destination). Verify failure,
   recovery, missed heartbeat and FLAT_VERIFIED. Keep the existing Daily
   monitor running until the Aggressive monitor has proved operation while flat;
   retire/pause the old Daily monitor and alert before any Aggressive entry.
   Preserve the old monitoring history.
4. Only then authorize the exclusive Aggressive sender, schedule completed-bar
   model checks plus bounded fallbacks, and reconcile existing protection on
   independent cycles. Verify the first real virtual BUY/exit with public fills.
   Mainnet and Intraday remain disabled.

## Validation

The new tests use actual isolated durable journals and fixture transport,
including no replay after unknown/partial send, fresh 30-minute entry and exit,
same-bar lockout, model source/receipt validation, cross-checked terminal
evidence, separate monitor state and fresh delivered admission, and held
operational entry points. No API key, real order or external alert is used by
the tests. No claim is made that any Aggressive order has executed.
