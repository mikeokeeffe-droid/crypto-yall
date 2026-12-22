# Aggressive SOL — held Testnet preparation

Scope: read-only signal observation, not an execution release. Based on
review/daily-sol-scheduler-20261222 at 48acdaa2f5a78733a5e44ca61f181e59a5ebb640.
The legacy 30-minute strategy is unchanged. SOL's existing profile is long-only;
pyramid counts are reported for research, never executed. Candidate leverage 1x
and max one position are proposed trial limits, not trading permissions.

The adapter pins the source files, requests the legacy 1000-hour public
Hyperliquid candle history, rejects stale, forming, missing, duplicate and
malformed candles, and computes the original model without loading the old
executor or credentials. Public market data is not a private Testnet account
snapshot. No service, timer, order sender, or alert is installed or activated.

## Offline verification

Run from the root with the project's numpy, pandas and scipy dependencies:

    python -m unittest -v testnet_paper_review.test_read_only_original_aggressive_sol_signal

11 offline tests passed locally, including an actual original-model computation
on synthetic data. This does not demonstrate a genuine current market signal,
Testnet order acceptance, exchange-side protection, or profitability.

## Next stages (all held until separately reviewed)

1. Read-only public-data smoke test on the dedicated review host.
2. Persist independent Aggressive receipts with closed-bar deduplication,
   source identity and a no-trade default.
3. Build separate Testnet-only monitor, scheduler and isolated sender review;
   require explicit account/position/order reconciliation and exclusive ownership
   of SOL before any signed action. Do not copy Daily receipts or credentials.
4. Verify entry/exit, stop protection, reduce-only close, trigger reconciliation,
   profit protection, duplicate suppression, restart and Telegram/watchdog failure
   handling using synthetic/fake transport first.
5. Before any authorized virtual execution trial, prove it is using Testnet,
   confirm the account is flat and other SOL senders cannot operate concurrently.
   Keep the existing Daily release unchanged during preparation.
6. No Mainnet activation, no live strategy change, and no deployment authorized
   by this branch. Real-money readiness must be assessed separately.
