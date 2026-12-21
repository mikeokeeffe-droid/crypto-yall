# Daily SOL signal-to-transport review — 21 December 2026

The dedicated operator completed the separate Testnet timed round trip
from PR 60 (b159b2930e78f1612469037de231e0740e1f02cd). At 20:01 UTC the
terminal showed repeated protected-bracket observations. At 20:02 UTC
it showed the 60-second timer reached and
`TIMED_REDUCE_ONLY_CLOSE_FILL_VERIFIED` with 0.34 SOL exited, positions 0
and open orders 0. This verifies the actual timed virtual round trip,
not that the Daily strategy is profitable or that a price-triggered
protective child has executed automatically. Restore the consumed timed
source hold; the already-installed release remains untouched and its
claim directory must be preserved.

The next adapter runs the original pinned Daily SOL model without
importing the original executor. It checks the completed previous UTC
daily candle, genuine fresh new BUY (original SOL profile disallows
shorts), and re-establishes the exact prior timed fill evidence and
account flatness through the existing public Testnet reader. A flat,
hold-long, or exit signal yields no entry preview. A fresh BUY can
produce an indicative bracket using the already-tested transport shape:
maximum 20 virtual USDC, isolated 1x, original +2%/-1% reference triggers
and explicit buffered execution limits. It is not a request, signed
action, executable plan or authority. The timed close was an execution
fixture, not a Daily strategy exit rule.

Optional immutable per-bar receipt in a new private state directory
means a repeated scheduled run cannot create a second review for the
same bar. It never writes original journals or trial records. The
prepared timer runs at 01:30 UTC (chosen to be after the existing
01:15 UTC Daily model job); it is deliberately not installed or enabled
by this PR. Stage the package plus the exact pinned original model
sources in a root-owned review root; bind only the completed timed
trial evidence and allow a separate cache for public market data.
The executor source is inspected for its reviewed Git blob only, never
imported. No key directory is mounted. Confirm an actual host model
review and prior proof before enabling the distinct read-only timer;
avoid duplicate Daily model work when choosing eventual schedule.

Original sender/rescue and watchdog commissioning holds stay in place.
No automated trade, Mainnet, scheduler of any order sender, or
strategy parameter changes are authorised. Timed exit proof is not
continuous-watchdog or natural protective-exit proof.

Local results: 7 bridge tests passed. 79 supervised tests ran
(78 passed, 1 actual-SDK test skipped locally; SDK test previously passed
on the host). The full HMM/yfinance real model has not run in this
candidate yet. No real exchange order or key access.
