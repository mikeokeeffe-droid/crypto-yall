# Daily SOL held model-close and cross-checked evidence reader

Stacked on the Daily SOL lifecycle review (PR 62,
dbadd4e45cc76bc48ab49f65202ba09ee3369552). The previous real supervised
timed round trip succeeded, but the Daily strategy must never use its
60-second timer as an exit rule.

The new close intent is bound to the exact owned entry SHA, current
completed UTC model exit candle, fresh SOL reference and unchanged SOL
asset/size precision. One review-only reduce-only sell IOC for the exact
owned size, using the transport's earlier 3% buffered limit relative to
the new quote (not the old stop floor), with a ten-second nonce/expiry
window and separate deterministic cloid. Limits can fail to fill; no
automatic retry. A second protected observation before deriving this
wire and original signal freshness are required. No signing or order POST.

The lifecycle persists the model-close review claim before accepting a
full matching ACK. Missing/partial ACK permanently holds that claim for
inspection; do not assume that a missing ACK means the position is flat.
After a full ACK, the exact close orderStatus, position chain, full
unaggregated entry and exit fills, exact size/weighted average price, two
original child terminal states and two account-wide flat views are
required. A manual/foreign close or a protective child fill cannot be
recorded as the model close. A fully verified protective exit can retire
a watching/policy-only claim, but an unresolved model wire claim cannot
be retired by the protective-only branch.

The new bounded public reader uses userFillsByTime and userFills against
fixed Testnet /info with aggregation disabled. Reject a response of 2,000
or more items, mismatched records, duplicate tids, timestamps beyond
the inclusive interval, or an absent entry anchor. In the interval the
two views must be identical and the original exact proof must pass.
This deliberately refuses busy accounts or uncertain retention rather
than attempting unbounded pagination. The seven-day window bounds
evidence review, not strategy holding period. Both full returned views
are persisted in the separate private journal and rechecked on replay;
an oversized event holds rather than discards provenance. Read timestamps
and post-read account views must remain fresh. Cross-checking does not
replace exclusive account/process ownership.

Reference:
- https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint
- https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint
- https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api

The public reader and lifecycle transitions have fixture tests, not an
actual host run of this new adapter. The two local SDK wire checks were
skipped because the pinned SDK is not installed here. The original timed
fixture SDK check previously passed on the dedicated host. New model
close wire requires its own dedicated-host SDK check before a sender
release. Local: 13 new tests, 101 total ran, 99 passed, 2 SDK checks skipped.
The installed read-only Daily review timer and legacy incident remain
unchanged. No commissioning, actual orders, scheduler, keys, or Mainnet.
Required next: bind operational journals to a new exclusive Testnet
execution service and independent monitor/alerting, verify the live
reader and model close wire on the host without orders, and review
unknown/partial-ACK protection and recovery. No sender is enabled.
