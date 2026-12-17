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

## Commissioning configuration checkpoint (2026-12-10)

Reviewed candidate baseline for the following inventory (not an approval):
`59f12a6616d5bbb40d56d2b35ac698080d7ea8a7`.

Evidence reported during preparation:
- Ubuntu: 33 V2 offline tests passed across the five test modules at the
  respective tested revisions; the complete latest revision still needs
  a single independent test run.
- Transient sandbox: signing key inaccessible, legacy state hidden,
  trading state read-only and separate V2 state writable.
- Separate Secure Monitor check: one minute period and one minute grace;
  operator confirmed Telegram and email failure notifications.
- Private V2 heartbeat URL stored on Ubuntu; root ownership and mode
  0600 verified. Distinct from the legacy URL in the controlled failure test.
- Operator reported no Testnet positions and no open orders. These are
  point-in-time reports, not a fresh commissioning receipt.
- Legacy incident and backup integrity previously checked. The original
  check must remain untouched. Reconfirm its identity before commissioning.

Final architecture decision for review:
- Prefer one supervised, non-overlapping V2 invocation that obtains its own
  fresh read-only observation and sends at most one V2 success heartbeat
  directly. No externally supplied receipt, separate success trigger, or
  replayable handoff is needed. The separate heartbeat unit remains inert.
- Proposed cadence: 15 seconds after completion, with a bounded total
  service timeout covering both observation and HTTPS delivery. Verify
  timing against the separate one-minute Healthchecks period/grace.
- The service must use root-owned immutable code, a private V2 ledger
  linked to authenticated commissioning provenance, read-only trading
  state, no signer, no Mainnet or exchange order access, and restricted
  outbound access to the pinned Testnet read endpoint and Healthchecks.
- Deliver only the new heartbeat secret to the V2 process through a
  supervisor-controlled credential. Use an authenticated digest of the
  legacy destination for the inequality check, rather than disclosing
  the original secret to the V2 process. The candidate currently accepts
  both URLs and therefore needs adaptation and independent review.
- Keep the existing service and heartbeat units inert. A real release
  unit, credential validation, provenance binding, exclusive execution,
  restricted network policy and timer remain to be implemented/reviewed.
  Do not simply toggle the candidate hold constants.
- Commissioning requires an independently reviewed exact revision and
  authenticated, explicitly scoped operator approval. A fresh public
  flat/no-attempt observation and manual UI check are required before
  starting. Verify that loss of heartbeat alerts on the new check only.
  No healthy heartbeat before a verified observation. A missing or
  invalid observation must fail closed.

The latest GitHub workflow results and independent review have not been
returned. Offline passing results do not replace either requirement.
The evidence template remains HOLD_NOT_APPROVED; no release or activation
is authorized by this checkpoint.

## Trading status

The November 26 SOL release review remains NO-GO. Monitoring continuity
would not satisfy independent operational emergency-exit verification,
authenticated exact-trade approval, exclusive order-sender proof or a
fresh original Daily buy signal. No legacy bot changes, Mainnet activity,
incident clearance or trade release are in scope.
