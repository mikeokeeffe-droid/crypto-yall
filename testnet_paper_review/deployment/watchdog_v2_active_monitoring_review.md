# Held active-position monitoring — offline review only

The fixed held V2 integration opts into an explicit review-mode checkpoint
policy. The default private cycle remains flat-only. No public release flag,
sender, close/cancel authority or service activation has been added.

| Prior durable state | Write before reads | Exact completed receipt | New durable state |
| --- | --- | --- | --- |
| READY | PENDING | Clean FLAT | READY, sequence + 1 |
| READY | PENDING | Clean BRACKET_OBSERVED, operator attention | WATCHING, sequence + 1 |
| WATCHING | WATCHING_PENDING | Clean BRACKET_OBSERVED, operator attention | WATCHING, sequence + 1 |

Every transition requires the same binding and exact prior sequence and
ledger digest. A new accepted receipt must match the verified worker,
durable ledger and bounded private read exchange. A missing or wrongly
identified protection order, ambiguous read, interrupted worker, failed
cleanup or flat result after WATCHING cannot advance the checkpoint. Both
pending phases deny subsequent automatic cycles; there is no reset,
recovery, retry or automatic terminal-flat success. An operator must
reconcile the exit fill and remaining order statuses separately. The
existing consumed trial and legacy incident must remain preserved.

WATCHING is **not flat** and is **not a notification success**. No flat
credential is read and no flat delivery process is started. The existing
flat heartbeat will be withheld while a position is being watched; a
distinct authenticated active-position status/notification policy and
commissioned missed-cycle alerts are outstanding. A completed WATCHING
checkpoint demonstrates only that the exact reviewed bracket was seen in
the completed cycle, not that continuous host monitoring is deployed or
that either exit will fill.

Disposable private subprocess/SQLite tests exercise repeated verified
brackets across checkpoint reloads, missing/cancelled protection, flat
after active, worker cleanup failure, phase rollback denial, and the
default flat-only behavior. These are offline fixture results, not
evidence of actual host commissioning, position ownership or exchange
execution. Host exclusivity, pinned SDK verification and independent
review remain prerequisites. No trade or timer activation is authorised
by this candidate.
