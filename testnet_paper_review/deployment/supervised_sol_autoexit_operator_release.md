# Separate interactive virtual Testnet release — 21 December 2026

The held review candidate at d105af8eb335115620bdb50f801618f35487bd8d
passed 18 isolated tests with the operator's installed SDK on the dedicated
host. The subsequent read-only preview completed successfully and showed
0.34 SOL, 19.72408 virtual USDC, the fixed Testnet endpoint, and HOLD/no trade.
The preview has expired and cannot be reused as approval.

The operator explicitly confirmed the Testnet UI was open, other trading
bots were idle, and up to 30 minutes of human supervision was available.
This release changes only the separate automatic-exit adapter's local review
hold, not the original entry/rescue/first trial or V2 launcher holds. Its
new fixed claim directory must not already exist. The original attempt
and prior incident are preserved. The operator's attestation is not
proof of cross-host exclusivity; no independent third-party or production
commissioning review was performed.

The release is limited to the exact one-shot virtual Testnet fixture, not
an unattended bot. It must be separately staged root-owned, and started
only in an interactive terminal by testadmin. Fresh pinned SDK/manifest,
old state checks, confirmed previous closure, public account/agent/1x
verification, a newly generated plan and matching explicit interactive
approval phrase are mandatory. The signed request uses Testnet and at
most 20 virtual USDC planned notional; no Mainnet, retries, automatic
rescue, close/cancel or transfer. Do not pipe an approval into the process.

Stay with the Testnet UI. Missing protection, ambiguous result, loss of
connection or the supervision deadline means inspect immediately and
manually manage outstanding exposure/orders if any. Never repeat a
consumed attempt. Limit execution and natural trigger occurrence are
not guaranteed. The monitor is foreground-only and is not the installed
watchdog. A verified full protective exit would prove only that specific
virtual trial; the unattended bot and live deployment remain unreleased.

The review and test evidence in the prior candidate remains historical.
The separate released flag is tested only with fake signing/POST;
49 supervised-related local tests pass. No actual new order was placed
during release preparation.
