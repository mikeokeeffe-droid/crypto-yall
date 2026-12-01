# Legacy watchdog incident — monitoring continuity review (2026-12-01)

**HOLD — design only. No installation, API access, recovery transaction, order
submission or service activation is authorised by this document.**

## Basis and scope

The November 27 legacy watchdog recorded READ_FAILED before the attempted
egress-policy change. The original cause and any subsequent masked faults
remain unknown. Later flat observations do not reconstruct missing event
history. The old ledger has no trustworthy event revision history; the
new recovery transaction explicitly rejects it. The original ledger,
incident backup and historical Healthchecks alarm must remain intact.
The separate review of transport-failure classification is not evidence
that this historical incident was a transport failure.

The goal is continuity of **read-only observation**, not resolution of the
historical incident, release of a trading hold, or an emergency exit test.

## Proposed separate monitor (not yet implemented)

- Use a distinct, root-controlled deployment directory and service/timer
  identity; do not replace the existing unit or invoke the held recovery unit.
- Maintain a separate private monitoring ledger with complete event history.
  Its provenance must explicitly identify the preserved legacy incident,
  the historical gap, verified backup digest, exact deployed code revision,
  separate approval and commissioning time. Do not present a new clean
  ledger as proof that the old incident is resolved.
- Keep both trading journals read-only, the signing key inaccessible,
  and the legacy incident database outside the new service's writable
  namespace. Neither sender may run. No automatic trade or close action.
- Use a distinct external heartbeat/check identity labelled **monitoring only;
  legacy incident unresolved**. Never ping or mark the original incident
  check healthy from the new monitor. A heartbeat means a verified current
  observation only, not trading readiness.
- Start with offline fixtures. Unexpected errors, missing provenance,
  changing exposure, missing journals, or any unverified evidence must
  fail closed. Even a matched bracket requires attention. The new monitor
  must never suppress a genuine incident.

## Required evidence before any commissioning

1. Independent review of the exact monitoring-only code and unit; approved
   immutable root-owned deployment and independently verified dependency paths.
2. Root-controlled approval explicitly limited to monitoring continuity;
   verify both sender locks and exclude competing senders/processes. Verify
   key inaccessibility, read-only journal binds, distinct writable state,
   network isolation and pinned Testnet endpoint. Static shared CDN IPs
   alone are not proof of host-name isolation.
3. Read-only preservation checks on the original database and backup,
   including integrity, digest and retained incident; preserve the original
   logs and external alarm. Do not migrate or reset it.
4. Separately approved fresh public observations and manual Testnet UI
   confirmation of no positions or orders and unused entry/rescue journals.
   Any uncertainty stops commissioning.
5. Test the new monitor, its external notification route, and simulated
   loss of heartbeat in the isolated monitoring-only configuration. Verify
   that both original incident evidence and original alarm are unchanged.
6. Record the monitoring-only commissioning evidence, or report HOLD if
   any step cannot be established. Stop the new monitor on failure without
   altering the original incident or enabling any sender.

## Trading status

The November 26 SOL release review remains NO-GO. Monitoring continuity
would not satisfy independent operational emergency-exit verification,
authenticated exact-trade approval, exclusive order-sender proof or a
fresh original Daily buy signal. No legacy bot changes, Mainnet activity,
incident clearance or trade release are in scope.
