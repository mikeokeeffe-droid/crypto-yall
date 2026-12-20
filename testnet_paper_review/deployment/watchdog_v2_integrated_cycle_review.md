# Watchdog V2 integrated cycle — review only / HOLD

This is an offline integration candidate, not an installed service, a
commissioning approval, or permission to trade. No flags are released.
The original watchdog's persistent READ_FAILED incident and alarm remain
untouched; this change does not acknowledge, clear, replace or reset them.

## Implemented review boundary

- The protected checkpoint advances READY → durable PENDING before the
  fresh, invocation-bound private relay. Two distinct child processes use
  private stdin/stdout pipes; the supervisor checks each of exactly six
  canonical bounded requests and responses, in order, with up to two bounded
  public protective-order status results in the first detailed reply, and the final
  invocation-bound receipt. A seventh read, trailing data, failed exit,
  partial frame or elapsed deadline denies completion. Neither the observer
  nor relay obtains an exchange socket or a signing credential.
- Only a clean FLAT receipt and verified SQLite state can advance the
  checkpoint to its next durable READY. The existing worker boundary
  enforces the exact ledger digest and sequence. The held fixed candidate
  explicitly opts into WATCHING for an exact BRACKET_OBSERVED receipt, then
  persists WATCHING_PENDING before each further observation. A missing bracket,
  uncertain read or flat-after-active outcome cannot return to READY. No flat
  success heartbeat is sent during WATCHING. See watchdog_v2_active_monitoring_review.md;
  do not activate unattended trading. Other private callers default to flat-only.
- The separate delivery gate re-verifies pinned host/operator context and
  the new checkpoint, checks that the root-owned V2 URL hashes to the
  policy's enrolled V2 digest and differs from the legacy destination
  digest. The legacy URL is never loaded. Only the V2 URL and legacy digest
  are conveyed over a private pipe, not argv, environment or journal.
  Delivery is attempted once; a fresh challenge and exact ACK plus normal
  child exit are required. A failed or ambiguous send is not retried.
  READY remains committed on delivery failure; the heartbeat monitor
  must independently detect missing success signals.
- Actual process tests use disposable SQLite state, two isolated local
  read-process fixtures and a third delivery-process fixture. No HTTP
  requests, real credentials or VPS state are used. Synthetic account
  data are not proof of actual flatness or live host isolation.

## Release blockers

The integration seams now have a separate held fixed-launcher candidate
(described in watchdog_v2_service_launcher_review.md), not a commissioned
production spawner. An independent host review must establish the fixed
worker identities, pipe ownership, full service/cgroup cleanup
(including partial spawn), and distinct OS-level egress enforcement for
the broker and heartbeat services. A helper process exiting is not proof
of entire service cgroup quiescence. Independent verification is required
of the signed host approval, local artifact manifest, protected anchor,
credential permissions/digest, separate heartbeat destination and actual
missed-heartbeat notification, and sender exclusivity. The existing legacy
alarm remains enabled. No automated order, cancellation, close or live
trading authority is introduced.

Do not deploy as-is, install timers, change holds, or replace the legacy
incident database based on these offline results.
