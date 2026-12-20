# VPS diagnostic evidence — 20 December 2026 (not release approval)

Operator screenshots supplied in chat at approximately 11:52–12:00 Dublin time.
This record transcribes observed results, not independently signed host evidence.
No production service was installed or activated by these diagnostics.

- systemd 259 with BPF framework in the build; cgroup2fs observed.
  bpftool command returned no path.
- Disposable IPv4 TCP/443 tests: unrestricted 1.1.1.1 and 8.8.8.8 connected;
  deny-all blocked both; allow-one connected to 1.1.1.1, blocked 8.8.8.8.
  These are six address-filtering outcomes, not proof of port-level restrictions.
- Disposable observer: trading state read-only true, V2 state writable true,
  signing key readable false, legacy state accessible false, IPv4 socket
  creation blocked. Temporary service success. No key contents read.
- Disposable broker and heartbeat dynamic-user checks: both unprivileged,
  each denied access to trading, V2 and legacy state and unable to read the
  V2 heartbeat credential path. These ten outcomes are diagnostic evidence,
  not proof of the complete held service launch.
- Actual TLS handshakes only, no HTTP body, account query or heartbeat:
  Testnet and heartbeat each returned TLS 1.3 VERIFIED twice. Testnet
  resolved to 52.85.154.124 then 52.85.154.76; heartbeat resolved to
  178.63.26.145 then 188.40.122.95. Do not enroll these transient addresses
  as fixed pins. The rotating-address observation motivated signed fixed
  hostnames and short-lived per-invocation leases.

Outstanding: prove the actual local resolver Varlink socket/peer, fixed
service launch, cgroup cleanup, complete kernel port restrictions, checkpoint
and signer/sender isolation, independently authenticated host/operator
approval and actual V2-only missed-heartbeat notification. Legacy incident
and alarm remain unresolved and untouched. No trading authority.
