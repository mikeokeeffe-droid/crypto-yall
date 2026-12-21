# Daily SOL lifecycle controller — candidate, 21 December 2026

Host evidence: 20:02 UTC the independent timed Testnet fixture verified a
complete 0.34 SOL automatic reduce-only close, no positions or open orders.
20:09 UTC the pinned Daily model returned sell_exit for the 20 December bar,
Bull regime, transition 1 -> 0; the evidence adapter reverified the timed
close and produced no new BUY preview. At 20:11 UTC the read-only review
timer was installed/enabled for 01:30 UTC. Neither timer nor this candidate
has trading authority. The installed timer's RuntimeMaxSec warning is
non-blocking because its separate TimeoutStartSec=720s is configured.

The candidate introduces a reusable, exclusive append-only **review**
journal, separate from all installed evidence, with original model observation
and exact tested bracket shape bound to one completed Daily bar. It never
automatically creates the journal or opens a signer. Restart preserves
pending entry/exit claims and prohibits duplicate entry in an consumed bar.
ACK validation is not protective evidence: a subsequent observation must use
the exact saved plan/ACK, two account-wide views and independently resolved
child orders. Model zero desired position (including missed sell edge)
proposes a model exit only for an exact currently protected owned long.
A fresh BUY while watching never adds exposure. No 60-second timer forms
part of the Daily strategy.

A separately bounded **inert** seven-day protective-fill proof accepts only
an exact child fill and sibling terminal state with complete ordered fill
history and flat views. The original 30/90-minute supervised proof and public
reader are unchanged. The new journal persists the raw bounded terminal
evidence and rechecks it on replay; only verified protective closure allows
another fresh completed-bar review. Manual/other closure, interrupted claims,
foreign/unprotected exposure and read failures must hold for investigation.
The seven days is a proof bound, not a holding-period or automatic exit rule.

Not supplied yet: operational journal identity/rollback protection and
exclusive process commissioning, complete multi-day live fill-history
reader, exact durable model-close wire + independent closing-fill proof,
sender admission, automatic missing-protection response, alerts connected
to the new lifecycle, and a reviewed operational release. Test fixtures can
inject observations; those never become exchange authorization. No service,
scheduler activation, old incident change, secret access or actual order
is made by this branch. Existing Daily review timer remains unchanged.

Local tests: 14 new lifecycle fixture tests plus adjacent regressions,
88 total ran, 87 passed, one actual pinned SDK test skipped (SDK absent in
the local review workspace; it passed during the earlier dedicated host
timed trial verification).
