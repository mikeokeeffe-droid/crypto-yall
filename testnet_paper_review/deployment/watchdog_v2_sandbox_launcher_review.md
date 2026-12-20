# V2 fixed sandbox launcher / invocation IPC — HOLD

**Review candidate only. No installation, public API access, heartbeat,
order, close, incident clearance or Mainnet activation is authorised.** The
legacy watchdog and alarm are unchanged. Existing held systemd units,
commissioning evidence and all hold flags are untouched.

## Candidate protocol

1. The root-controlled supervisor must already hold its exclusive checkpoint
   lock. Its authenticated context verifier must succeed and the exact
   binding and sequence must be in durable `PENDING`.
2. A fresh cryptographically random challenge is generated internally. The
   root launcher builds a fixed, uniquely named transient `systemd-run`
   oneshot command. It accepts no caller-specified executable, shell, unit,
   receipt, address, URL or credential. Its inherited stdin/stdout pipes
   carry only the bounded challenge and receipt envelope; stderr is discarded.
3. The held observer's fixed import path reads a single challenge and calls
   its own read-only observer. The bounded reply repeats the nonce, binding
   and sequence, includes an exact receipt schema and no account or secrets.
   Reply mismatch, duplicate fields, nonzero process exit, oversized output,
   timeout or ambiguous result fails closed. No result or invocation is retried.
4. The context verifier is checked again and the same pending checkpoint
   must still be present. The existing worker boundary independently checks
   the receipt and actual ledger snapshot, and only the supervisor's durable
   next-sequence `READY` can permit its separate delivery component.

The candidate transient unit deliberately denies **all network access** and
has neither signer nor heartbeat credentials. It runs under `testadmin`,
read-only trade-state mount, isolated V2 writable ledger, protected home and
system, no new privileges, restricted address families and an eight-second
oneshot start timeout. The local pipe runner bounds output and time; on
failure it kills its unfinished local process group and requests a best-effort
stop of only the uniquely named transient unit. This is not a claim that a
live host cgroup has been proven quiescent; the persistent checkpoint remains
held after an ambiguous observation.

## Trust and review limits

Direct inherited IPC and a fresh challenge correlate a reply with the fixed
launcher invocation. A challenge is **not** a signature, independent worker
identity attestation, authenticated operator approval or proof of a genuine
exchange read. The trusted system manager, executable/import/dependency
provenance, exclusive ledger access and authenticated host context must be
established separately before a real release. Fixed paths and sandbox flags
alone do not establish this trust. The candidate's own entrypoints remain
held; there is no public launch or standalone observer command. Its private
`verify_context` and delivery seams are not supplied by an operational
adapter and must not be filled with untrusted caller callbacks.

## Offline evidence

The tests exercise the real stdin/stdout pipe with disposable local Python
subprocess fixtures, exact bounded wire schema, exit status, timeout,
oversized output, replay and fixed restrictive argv. A real SQLite ledger and
locked checkpoint test proves an old reply cannot authorize a second mock
heartbeat; the PENDING checkpoint remains latched. No real systemd unit is
started and no real heartbeat, exchange or trading data is requested.

## Still required

- Independently review and complete the held root/approval verifier candidate
  in `watchdog_v2_host_context_review.md`; establish real enrolled operator
  trust and full executable/dependency provenance. Confirm actual systemd
  process and cgroup lifecycle, pipe isolation and cleanup on the intended
  Ubuntu version. Prove exclusive physical V2 ledger binding across
  invocations, not just within a cycle.
- Authenticated, minimal egress design for the pinned Testnet read-only
  endpoint (network denial is intentional in this candidate) and separately
  authenticated V2-only heartbeat delivery; prove the legacy secret/destination
  and signer remain inaccessible to the observer.
- Review exact release service/timer, genesis, credentials, legacy evidence,
  both sender holds, current approval, fresh flat/no-attempt evidence, and
  independent notification/outage tests before monitoring-only commissioning.

Keep `HOLD_NOT_APPROVED`. Do not toggle candidate holds, install review units,
clear the legacy incident or interpret monitoring as trading authority.
