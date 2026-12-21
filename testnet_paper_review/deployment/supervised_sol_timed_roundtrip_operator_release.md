# Separate interactive timed virtual Testnet release — 21 December 2026

PR 59 at e3d30d6d9473f00376db3d4ffcc339f2033368f6 passed all 78
tests on the dedicated server at 19:53 UTC, including the actual pinned
SDK's entry and reduce-only IOC close wire construction. The user
explicitly confirmed readiness to supervise the short virtual trial with
the Testnet UI available as a fallback.

This separate branch changes only the timed fixture hold flag and expands
the offline simulated interactive round-trip tests. All earlier entry,
emergency, V2, supervised and near-exit holds and consumed records remain
unchanged. The original watchdog incident remains unresolved. 79 tests
ran locally, 78 passed and the actual SDK-only test was skipped locally;
the real pinned SDK is required and the released package must pass its
server suite before execution. No new exchange request occurred during
this preparation. No independent third-party production review.

Operator must use the exact separately staged root-owned release as
unprivileged testadmin, with the dedicated Testnet account, other agents
and senders idle, no existing timed trial directory, and UI access to
manually inspect/close/cancel if necessary. One newly generated expiring
plan and matching interactive approval phrase cover the exact bracket and
conditional reduce-only close. Do not pipe approval, reuse a prior phrase,
or bypass a HOLD. One entry and at most one close, Testnet virtual only,
up to 20 virtual USDC at isolated 1x, 60 seconds minimum from entry ACK
before the close, 105-second send boundary and 150-second verification
boundary from the ACK, not from approval. Allow approximately three
minutes from approval and remain available until the result is verified.
The original +2%/-1% reference protective fixture is deliberately used
so that the timer, rather than a natural price trigger, can be exercised.

No guaranteed fill, no automatic retries or new broad cancel authority.
On ambiguous or partial outcome, missing protection, or remaining
positions/orders, inspect the Testnet UI immediately and manage manually.
Never delete or repeat the consumed attempt. Success requires exact fill
evidence and flatness, not a transport ACK. This is not a production or
unattended strategy release, and Mainnet remains blocked.
