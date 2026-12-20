# V2 worker boundary review — HOLD / monitoring only

This change is a candidate for independent review, not a deployment or
commissioning approval. The legacy `READ_FAILED` incident, its database and
its original alert remain unresolved and must be preserved. Neither sender,
trading, closing, incident clearance, nor Mainnet access is authorised.

## What this candidate adds

- The root-side checkpoint orchestration invokes one private worker interface.
  The supervisor reads bounded V2 ledger bytes directly from a pinned file
  descriptor; it no longer has to trust a worker-supplied snapshot for this
  integration path. Private directory and ledger ownership/modes, hardlinks,
  symlinks, SQLite sidecars, and within-invocation file replacement are checked.
  The privileged snapshot code does not deserialize worker-writable SQLite.
- The worker receipt is a bounded ASCII JSON document with an exact schema,
  duplicate-key rejection and no account, token, or exception fields. Only a
  fresh `FLAT` receipt with no incident or operator attention can proceed;
  all trading/closing flags must remain false.
- The worker checks the actual checkpoint before observation and again before
  delivery: durable PENDING precedes the read and durable READY for the next
  sequence and the observed ledger digest precedes the one delivery attempt.
  A failed or ambiguous operation is never retried within that invocation.
- The fixed-path observer candidate remains held, even when called directly.
  Its CLI remains inert. No service file, timer, existing hard hold, legacy
  path or heartbeat configuration was changed.

## Evidence and limits

The new offline tests use real disposable SQLite ledgers and the existing
locked checkpoint store. Synthetic receipts and mock delivery exercise normal
consecutive cycles, malformed receipts, fault latching, sidecars, file
replacement, premature delivery and delivery failure. Network socket creation
is forbidden by the fixtures. This is not a live Hyperliquid or alert test.

A successful flat cycle can leave ledger bytes unchanged because the current
ledger records faults, not each successful observation. File hashes alone
cannot distinguish byte-identical copies across invocations or authenticate a
worker; the supervisor's independent sequence anchor and an exclusive,
authenticated process/ledger binding are still necessary. The snapshot checks
are not protection from malicious root or whole-host rollback.

## Remaining release blockers

The private callbacks are dependency seams, **not an authenticated sandbox
launcher or a released operational adapter**. Before any service installation:

1. Independently review and complete the held fixed IPC launcher candidate
   described in `watchdog_v2_sandbox_launcher_review.md`. Its actual host
   identity, systemd lifecycle, executable provenance and exclusive physical
   ledger binding across invocations still need proof. No externally supplied
   observation or command is permitted.
2. Implement the root-controlled approval and context verification, including
   exact reviewed code, interpreter/dependency integrity, legacy backup/alarm
   preservation, both sender holds, current approval, and fresh commissioning
   evidence. Prove signer and legacy state are isolated from the worker.
3. Independently validate a host-level network policy that confines the
   observer to the pinned Testnet read endpoint and permits only the separate
   V2 heartbeat destination from the reviewed delivery component. Validate
   credential provenance and separation; never expose or reuse the legacy URL.
4. Review the real service/timer, genesis checkpoint, timeout/failure alert
   behaviour, and commissioning process. Do not toggle any candidate holds or
   install the existing intentionally inert review units.
5. Commission only a separately approved monitoring-only release after
   sandboxed read-only and outage/notification tests. A healthy V2 check is
   never trading authority and does not resolve the historical incident.

Until these conditions are met, retain `HOLD_NOT_APPROVED`.
