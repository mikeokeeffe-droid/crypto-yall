# Held fixed V2 service launcher — independent commissioning required

The new supervisor-review service is an inert template, not an installed unit.
It must not coexist as an active service with the earlier V2 candidate; the
legacy watchdog and alarm are independent and must remain enabled. The old
V2 candidate service and held timer were not changed. No unit is installed,
started, enabled, reset, or released by this review.

## Candidate wiring

The root supervisor holds the protected checkpoint lock, verifies the signed
host context, and reads only the pinned root policy and V2 heartbeat credential.
For each one-shot cycle it generates exact transient service identities:
the existing unprivileged observer has no IP network and can read the trading
journals (never the key) and write only the V2 ledger; a unique dynamic broker
identity receives no local trading state, signing key or heartbeat URL; a separate dynamic
heartbeat identity receives the verified V2 URL only on its private pipe.
Root policy version 3 requires the exact two fixed `endpoint_hosts` values
(`api.hyperliquid-testnet.xyz` for broker, `hc-ping.com` for heartbeat),
plus the measured systemd-resolved executable. Earlier policy versions HOLD.
The trusted root supervisor is still IP-network-denied. The held resolver
queries only those names via the protected local systemd-resolved Varlink
Unix socket. It requests network DNS without local synthesis, cache, zone,
search or stale answers; validates a bounded complete IPv4 answer set and
socket ownership/peer credentials; and grants one short-lived numeric address
lease for the corresponding child. Every invocation resolves again. The
child gets just that single address allow list, no DNS or fallback, and
authenticates the original fixed hostname/certificate before HTTP.

The worker address may rotate; the signed authority is for the fixed role
and hostname, not a persistent broad IP list. DNS answers are not themselves
authenticated unless the resolver/zone provides authentication; the original
TLS name check remains mandatory. A failed lookup, nonpublic answer, stale
lease, overlapping broker/heartbeat address or TLS failure is HOLD.

This is **not proof** of systemd cgroup-BPF enforcement, TCP-port filtering,
resolver configuration integrity, or TLS destination identity by itself.
Allowing an IP does not alone enforce hostname or port; independent full
kernel/filter/port controls must still be tested.

The launcher tracks every attempted unit name before process creation. After
read completion, the exact units must be inactive/dead with no job or main/
control PID, and their cgroup directories absent before the supervisor can
commit READY. Failure during partial spawn also attempts cleanup of every
recorded exact unit. The delivery child receives the same treatment after its
ACK. A systemd-race or cleanup ambiguity is a HOLD; this code is not proof of
real kernel quiescence. It does not stop any legacy unit.

## Host commissioning sequence (read-only inventory first)

1. Establish actual systemd version, unified cgroup v2 mount and available
   controllers. Determine whether kernel and privileges support cgroup BPF.
   This inventory does not by itself prove enforcement.
2. Independently validate root-owned deployment, pinned executables and local resolver service/configuration,
   signed operator identity, protected anchor provenance, legacy backup/alarm,
   sender locks, public account flat/no orders and all journal/credential modes.
   Never disclose the heartbeat URL, key, machine ID or approval signature.
3. On the host, in dedicated disposable **non-trading** namespaces, establish
   that no observer network, legacy state, signer, credential or writable
   trading journal is accessible. Verify denied unrelated public and local
   routes, allowed leased address/port only, fixed TLS identity, no DNS
   fallback, and that dynamic identities cannot see one another's secrets.
   Require independent positive/negative egress and port restriction evidence.
4. Verify exact unit and descendant cleanup after success, timeout, failure,
   and partial creation. Verify the V2-only missing heartbeat alert actually
   fires and the legacy alarm stays active. Do not use a production URL for
   rehearsal. Prove exclusivity and actual sender holds.
5. Review the real evidence, merge only an independently reviewed candidate,
   and obtain separate monitoring-only commissioning approval. No Mainnet,
   order, cancellation, close or incident clearing authority.

All review flags and CLI entrypoints remain held. The isolated service
commands, cgroup cleanup and DNS lease/allow-list behavior were unit-tested with mocks, not executed
on the production host; the earlier real local pipe tests remain offline.
