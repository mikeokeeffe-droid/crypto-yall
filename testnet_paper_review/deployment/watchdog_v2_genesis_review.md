# First-time V2 genesis — review only

The operator's 20 December VPS inventory showed the V2 state directory
exists, mode 0700 owned by testadmin, and is empty. The private root
checkpoint directory, checkpoint and lock are absent. This is a plausible
first-start situation, not permission to replace any existing state.

## Phase 1 — protected staging, no activation

The held root preparation adapter requires an independently reviewed,
installed artifact and measured manifest, an explicitly identified reviewed
commit, and absent administrative directories plus an empty V2 directory.
It creates only new root-controlled directories and a durable STARTED marker.

A fixed unprivileged transient snapshot child, with the original legacy
directory mounted read-only and no IP network, creates an online SQLite
backup of the existing unresolved legacy incident. It validates integrity
and a nonempty incident, and returns bounded bytes over a private pipe.
Root stores bytes but never opens the user-owned legacy database using a
privileged SQLite parser. The original alarm and database are untouched.
Real snapshot/cgroup cleanup and active-writer behavior require host evidence.

A new V2 SQLite database is generated separately in protected scratch using
the reviewed initializer. The protected stage binds its exact hash to the
reviewed commit, measured manifest, and legacy backup hash. No V2 ledger or
runtime checkpoint is published yet. Never copy the legacy ledger as V2.

The staged genesis binding is a proposed record, not an operator signature or
authorization. Root-controlled enrolled key, real host measurement and signed
operator policy/approval are independently required. Private keys and secret
URLs must never be shown in chat or stored in the repository.

## Phase 2 — authenticated one-time publication, still no activation

Verify the actual signed host context against the staged binding, current
manifest, preserved backup and exact reviewed commit. Create an exclusive
INSTALLING marker, publish the exact staged V2 bytes in the pre-existing
empty V2 directory (never replace an existing file), verify byte identity,
recheck the same signed context, then exclusively create checkpoint lock and
READY sequence 0 checkpoint. Fsync files and directories. A last root-owned
GENESIS_COMPLETE marker gates the privileged runtime store. An interrupted or
partial launch cannot be silently retried because markers and administrative
directories remain; root runtime rejects a missing final marker.

A clean V2 initial state is not a cleared legacy incident or evidence of
current flatness. This procedure never enables a service/timer, sends
a heartbeat, signs an order, cancels, closes, or initializes trading state.

## What remains before host use

Review and deploy the exact approved artifact; verify genuine first-start
provenance and sender/ledger exclusivity, real checkpoint root control,
actual snapshot mount and cleanup, independently enrolled operator identity
and signed policy, V2-only heartbeat notification and complete egress controls.
The deliberate holds and inert CLI remain. Do not copy isolated snippets to
the host to bypass this process or toggle review flags.

Offline tests exercise actual disposable SQLite backup, stage and genesis
publication, interrupted staging/publication, existing state refusal, tampered
bytes, mismatched fixture scope and absent completion marker. The signed
host context verifier has its separate real disposable Ed25519 tests. The
root production adapter itself has not run on the VPS.
