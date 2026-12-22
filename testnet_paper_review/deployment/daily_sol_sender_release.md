# Assigned Daily SOL automatic virtual Testnet release

This is the operational successor to the held signed scheduler. It is not a
Mainnet release. All former one-shot, emergency and watchdog review holds are
unchanged. The sender is not activated by a GitHub change or by running tests.

The operator explicitly commissions the exact fetched commit on the actual
Ubuntu Testnet VPS. The one-time script requires the independent monitor
timer, checks old sender journals/holds and flat/funded isolated-1x Testnet
state, tests the SDK copy and 144 offline tests, initializes a new durable
transport ledger without resetting prior state, binds root-owned sources and
state identities, tests the real keyless model service, and verifies a fresh
delivered monitor admission receipt. It refuses to overwrite an existing
release or state. An interrupted install must be inspected; do not rerun or
remove the persistent state. Before approving, confirm that no other bot,
manual order or external copy of the agent is concurrently used.

The script requires the typed phrase ENABLE VIRTUAL SOL AUTO. After passing
the checks, it **moves** the existing dedicated Testnet key intact to
root-only /etc/crypto-yall/daily-execution-sender/agent.key. This is intentionally
not a second persistent copy; the old home key path will no longer work.
The key is never printed or placed on a command line. It remains recoverable
in root custody. The sender receives it as a systemd credential only; the
separate model UID does not. No old order/incident journal or monitor
credential is modified. The existing read-only review and independent
monitor remain enabled. The original review may report HOLD while a new
owned position is open because its historic review required flatness.

The keyless model uses the pinned original SOL completed UTC Daily candle.
Its timer runs at 01:35, 03:35, 06:35, 09:35, 12:35, 15:35, 18:35 and 21:35 UTC;
the later runs are fallback opportunities for missing data or safe admission
deferrals. The model service hands the sender a short-lived source-bound
receipt and triggers it on success. A separate sender timer checks terminal
reconciliation after 60 seconds of inactivity. The monitor continues at its
existing cadence. A sender may defer without claiming when public reads,
source, model freshness (15 seconds), gate or locking are unavailable.
This can miss a genuine buy for the day; it never invents or replays one.

The existing 1x, 12–20 virtual-USDC long bracket sizing, quote/stop/take and
reduce-only close constraints are unchanged. Only a genuine new Daily BUY
is eligible. An owned long is held until its protected exit or a completed
Daily model flat signal; the old 60-second transport trial was not the
strategy. A close can fail or partially fill, and the monitor may latch.
Unknown claims never resend. The proof history is bounded (seven days);
older exposure or missing/extraneous protection requires operator review.
The monitor does not automatically rescue a position and the actor does
not cancel or close unrelated positions. No independent proof of market
profitability, natural TP/SL fill or actual scheduled model exit is claimed.
A root administrator or another machine holding a copy of the agent can
still bypass local scheduling; the monitor and sender share testadmin UID
and do not resist privileged rollback. The model is a distinct static UID.
The SDK copy is root-owned; the separate existing model venv remains the
previously commissioned runtime under ProtectSystem=strict.

Emergency stop, if needed: disable both new timers and stop the model and
sender services, inspect the Testnet UI and close/cancel as needed. Do not
clear the monitor latch or delete any state. A running/exchange-submitted
order can survive stopping the service. Root can revoke the approval file
only after reviewing any in-flight state; do not remove the agent secret.
