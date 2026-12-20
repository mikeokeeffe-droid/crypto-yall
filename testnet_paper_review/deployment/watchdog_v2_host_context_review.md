# V2 root-controlled host and operator context — HOLD

**Review candidate only / `HOLD_NOT_APPROVED`.** No approval enrollment,
real host access, installation, service activation, API reading, notification,
trading, closing, incident clearance or Mainnet use is authorised. Preserve the
legacy `READ_FAILED` record and original alarm. Both senders remain held.

## Independent trust model

A separately authenticated administrator/operator enrollment must establish a
private root-controlled policy directory. The proposed fixed directory is
`/etc/crypto-yall/watchdog-v2-supervisor`, mode 0700; all five proposed files
below are regular, root-owned mode 0600, with one link. These are **proposed
release inputs, not files that exist or should be created now**:

| File | Purpose |
| --- | --- |
| `host-policy.json` | Independently enrolled host, reviewed commit, deployment manifest digest, binding ID, enrolled public key hash, operator reference, preserved legacy backup hash, distinct approved destination digests, expected executable hashes, and the two fixed approved endpoint hostnames (policy version 3; earlier versions hold). |
| `operator-ed25519.pub.der` | Exact enrolled Ed25519 SubjectPublicKeyInfo DER public key, not a private key or an exchange key. |
| `approval.json` | Canonical signed monitoring-only envelope with exact policy hash, host fingerprint, binding ID, enrolled-key hash, and the scoped commissioning record. |
| `approval.sig` | Detached 64-byte Ed25519 signature from the independently enrolled operator's off-host key. |
| `legacy-incident-backup.sqlite3` | Root-controlled preserved evidence copy whose exact bytes match the enrolled digest. The original incident is never reset, opened for writing, or replaced. |

Canonical JSON means ASCII UTF-8 bytes with sorted keys, compact separators,
no trailing newline, duplicate keys or nonfinite numbers. The approval is
verified over those exact bytes; the operator signing key must remain separate
and is never generated, loaded, stored or requested by the candidate. A
root-owned key pin prevents a self-supplied key in a signed document from
establishing authority. The trust anchor does not defend against malicious
root, malicious enrollment or whole-host rollback.

## Checks implemented

- Root-controlled path ancestors are walked without following symlinks.
  Private trust files are bounded, read through pinned directory descriptors,
  checked for regular type, ownership, permissions, hardlinks and stable
  metadata. Trust records are re-read after verification to detect a change.
- Machine-specific identity is derived with an application-specific keyed
  digest; raw machine-id is not printed or passed to the observer. The exact
  package manifest and four fixed executable file digests (Python, systemd-run,
  systemctl and OpenSSL) are measured rather than taken from an approval.
- The enrolled key hash and Ed25519 signature must match. The signature
  binds approval to the independently enrolled policy, exact host and
  checkpoint binding, operator reference, destination identities, evidence
  references and short validity window. Only `TESTNET_MONITORING_ONLY` is
  accepted; trade, close, legacy clearance and Mainnet flags remain false.
- The invocation verifier rechecks the context before/after the launcher and
  before delivery via the existing held supervisor. It pins the same policy
  and signed approval across the invocation, rejects clock regression or drift,
  and tests expiration again after verification. A failure poisons the
  invocation; a replacement approval cannot silently continue a cycle.
- All operational entrypoints, including the wiring into the held sandbox
  launcher, remain blocked. No signing routine or operational enrollment
  command is provided. Signature verification uses the fixed OpenSSL binary,
  exact Ed25519 key format and bounded input with suppressed subprocess output.

The local tests generate disposable fixture-only Ed25519 keys, verify real
signatures and simulate measured host values with separate fixtures. They
cover incorrect signatures or key enrollment, signed scope escalation,
wrong host/commit policy/binding or binary digests, mutable trust files,
legacy backup mismatch, destination reuse, expiry/clock changes and held
entrypoints. They do not authenticate the real operator or the Ubuntu host.

## Remaining proof and release blockers

The signed evidence references are not proof that the underlying host
conditions are true. Actual sender locks and exclusive process inventory,
physical V2 ledger binding across invocations, signer/journal/legacy alarm
isolation, unchanged original legacy incident, interpreter shared-library and
full dependency integrity, real systemd lifecycle and secure endpoint egress
still require separate verification. The measured executable digests do not
cover every shared library or dynamic dependency; the fixed root trust policy
and external independent review must authenticate the complete release.

The root policy binds the enrolled destination digests; this module does not
load the live heartbeat URL or demonstrate its actual separation from the
legacy check. A reviewed delivery/egress adapter must do so without exposing
legacy or V2 heartbeat credentials to the observer. The fixed public broker
candidate is described in `watchdog_v2_read_broker_review.md`; independent
host egress/process isolation and actual credential binding still remain.
The current transient launcher is intentionally network-denied.

A separate authenticated administrator/operator commissioning procedure must
establish a genuine approved key and policy, verify fresh flat/no-attempt
state, all evidence and notification/outage tests before service/timer
installation. Expiring approvals need an independently reviewed renewal
process; never silently extend validity. No candidate hold may be toggled to
skip these steps. A successful monitoring check is not trading authority.

The fixed-hostname policy and held service launcher are described in [watchdog_v2_service_launcher_review.md](watchdog_v2_service_launcher_review.md). The two signed hostnames cannot be changed by DNS; numeric leases are invocation-local, resolved through the trusted local resolver. The systemd-resolved executable is additionally measured. Real resolver socket/configuration and OS egress evidence remain required.
