# Exclusive Aggressive SOL independent monitor commissioning (monitor only)

The account owner selected only Aggressive, and paused the existing Daily
send-capable timers. The new monitor runs on the same virtual Testnet account
while the old Daily monitor remains active and the account remains flat.
No actual Aggressive sender or model unit is installed by this release. All
order/signer wrappers remain held. Never enable both strategies on this
account.

## Operator action

Make a separate Healthchecks check named Crypto Y'all Aggressive Testnet
Monitor (period one minute, grace one minute, Telegram and email configured).
Do not reuse the existing Daily check or paste a ping URL into chat. Fetch
the exact reviewed branch/commit and execute the reviewed commissioning script
locally under testadmin. The script asks for the new URL using a hidden terminal
prompt. A successful response, red failure notification, green recovery and
actual missed heartbeat must be observed before any permanent installation.

## Guardrails

- Validate old Daily model/sender timers disabled/inactive and services idle,
  Daily monitor active, no Aggressive sender/model unit, and all new paths
  absent. Archive the exact reviewed sources to a disposable root-owned
  staging tree. Pinned SDK wire and offline regression tests in an isolated
  network namespace; no keys mounted.
- Independently verify the existing Daily root assignment/approval, exact
  private state identities, IDLE journal and recent delivered FLAT_VERIFIED
  monitor admission, zero unresolved transport claims, and record its largest
  prior nonce. Recheck after the interactive alert test and compare immutable
  handoff facts. Two actual public flatness confirmations, no orders.
- Root-local temporary alert secret; compare against legacy, V2, and Daily
  digests before sending any test heartbeat. Use fixed HTTPS hc-ping.com,
  one request per test, no URL or secret in shell arguments, logs or source.
  Require operator confirmation after the actual missed-heartbeat interval.
- Only then install brand-new private lifecycle and monitor DB and root-owned
  source/identity/alert/handoff assignment. The permanent monitor has only
  account public read and a separate alert credential. Daily secret paths
  are inaccessible to it; no API-agent credential. Validate the delivered
  monitor receipt separately from service success before reporting readiness.
- Previous Daily monitor remains active throughout; preserve all old history.
  A later exclusive sender release must reverify the Daily handoff, fence
  the Daily model and sender, ensure its previous maximum nonce is exceeded,
  and retire the Daily monitor/check only after establishing the new one.
  Monitor credential is distinct, no accidental masking of old alarms.
- If an interruption occurs before permanent installation, only randomly
  named temporary work directories are discarded. If after permanent state
  creation, stop for review. Do not retry/reset/delete the new journal or
  monitor ledger. Never claim the monitor is commissioned based on unit
  installation alone.

## Validation

26 of the 27 dedicated tests pass locally; the actual SDK wire test requires
the pinned host SDK and must pass without skips during installation. The
shell script passed bash syntax checks. No VPS actions were run by the local
tests. The new monitor and alert must be verified by the operator on the host.
