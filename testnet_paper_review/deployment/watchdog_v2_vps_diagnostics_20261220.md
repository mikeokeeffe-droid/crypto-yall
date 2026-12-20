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

## Later observations (12:10–12:14)

- systemd-resolved active; fixed AF_UNIX diagnostic inside a network-denied
  service returned network-provenance public IPv4 addresses for both names.
  The diagnostic verified expected peer UID and exited successfully. This was
  not execution of the complete reviewed resolver parser.
- Three disposable cleanup probes (normal completion, failure, timeout) each
  reported not-found/inactive/dead, no job, MainPID=0, ControlPID=0, empty
  ControlGroup, and removed cgroup. Actual production partial-spawn and
  descendant cleanup remain to be verified.
- Root V2 supervisor checkpoint directory/file/lock were missing. Unit file
  inventory showed the original read-only watchdog and daily SOL signal
  timers enabled/active, daily order-plan timer disabled, no sender unit
  listed. This is not exhaustive proof of sender exclusivity.
- V2 directory owned by testadmin at mode 0700, empty; the expected V2
  ledger does not exist. No state created, reset or removed by these checks.

The observed first-start status motivates a protected two-phase genesis
procedure. The original incident remains unresolved and monitored.
