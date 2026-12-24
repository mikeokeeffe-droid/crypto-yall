# Phase A — operator-approved repair, no entry authority

The host passed the 54-test triggered exit review and 73-test shadow recovery,
including exact public Testnet stop proof, zero positions/orders, and original
fault preservation. This phase deliberately does not resolve the fault or
enable any trading. It does not change model parameters, risk levels, keys,
heartbeat destination, nonce ledgers, or Daily masks.

1. Stage root-owned exact reviewed code from the pinned Git object. Verify
   original installed manifests, approval, handoff, identity bindings, units,
   archived Daily fence, and unchanged original model files. Test all 76
   fixture tests with the actual pinned SDK and no network/credentials.
2. Ask the operator to authorize Phase A only. Stop model and sender timers,
   wait for in-flight services, then move the old root approval into a private
   archive. No new approval is created. Stop the Aggressive monitor timer and
   drain the current monitor cycle. The external check may report a missed
   ping during the brief maintenance window; do not pause it.
3. Archive the original two source trees and original release/assignment,
   install measured new trees, rebind only the manifests, commit and monitor
   assignment digest. The current agent key and Healthchecks URL are never
   copied or changed. Root checks the existing alert binding without logging
   its value. No agent key contents are read.
4. A keyless constrained transient service verifies the actual installed
   assignments, journal, exact settled original transport ACK/nonce floor,
   original fault timing, current public Testnet flatness and both independent
   fill histories. Append the precise terminal event with original evidence.
   No other journal/monitor/transport mutation, no signer or exchange write.
5. Restart the monitor only. Require a fresh real delivered FLAT_VERIFIED
   observation with the old incident still latched; keep the two sending
   timers disabled and approval absent. This is intentionally NOT readiness
   for trading. Stop if anything fails; do not rerun or overwrite archives.
   If installation succeeds but a subsequent step fails, attempt monitoring-
   only restart, preserving the red incident. If installation itself is
   interrupted, the missing approval and missed-heartbeat alert remain the
   fail-closed state; inspect before taking any further action.

The local test set excludes one SDK test where the SDK is unavailable; all
76 must pass without skips on the actual VPS before permanent changes.
The root/systemd installation itself is not executed locally. Later Phase B
must independently check the live receipt, explicitly acknowledge the exact
fault with audit binding and real green heartbeats, and issue a separately
approved sender release only after all additional agreed safety rules are
verified. Do not treat simulated heartbeat results as actual delivery.
