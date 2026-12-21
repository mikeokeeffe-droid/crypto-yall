# Held timed virtual SOL round-trip review — 21 December 2026

The operator requested automatic opening and closing instead of waiting for
a price trigger. This distinct candidate is deliberately held, including
both direct transport helpers; it does not change any original sender,
watchdog, near-exit candidate, or consumed attempt.

One fresh explicit interactive approval binds the exact <=20 virtual USDC
SOL 1x isolated Testnet bracket and one conditional reduce-only IOC close.
Use the previously verified original bracket policy (+2% TP/-1% SL from
reference, with the original 3% trigger execution price buffer); it is a
fixture, not a strategy signal. The predetermined close floor is the
approved stop execution limit. A maximum of two exchange requests is
possible, both signed in the Testnet domain and both claimed durably before
signing. No repeat after rejection, uncertainty or partial fill.

The monitor verifies full entry ACK, exact live position and both identified
protective children. It waits at least 60 seconds after receiving the entry
ACK (not after plan creation), then independently rechecks position and
protection immediately before a single conditional IOC close. The allowed
close window ends 105 seconds after that ACK; flat/exit proof is bounded to
150 seconds. Three bounded read-only verification attempts at most, never
a resend. If a protective exit occurs first, there is no timed close.
The timer's execution may take longer than 60 seconds due to verification.
The close can fail/partially fill, especially in thin liquidity or a gap.
No guarantee of fill, no broad cancellation authority, and no new exposure
from the reduce-only close. If both children do not cancel on flatness,
there is no automatic cleanup cancellation; request manual inspection.
Missing protection, ambiguous/partial entry, unrelated exposure, loss of
connection or unverified outcome requires manual management. A human must
keep the Testnet UI available for the short supervised trial, at most
about three minutes from approval. It is not an unattended daemon.

Completion requires exact closing order ID/client ID, full closing fill
history (not merely ACK), both matching terminal child histories and two
account-wide consistent zero-position/zero-order snapshots. A separate
timed-close classification cannot mistake an unrelated/manual order or a
protective exit for the new timed order. Early protective execution is
classified by the existing independent protective-order evidence reader.
If a close ACK is missing, never claim timed success. Original two prior
closure proofs and near-operator hold remain mandatory; no old journal or
trial directory is reset.

SDK's IOC/reduce-only and expiresAfter interface checked against the
official Hyperliquid exchange endpoint and error response documentation.
Actual installed SDK 0.24.0 entry AND close wire tests still mandatory on
host; local SDK is absent. 78 targeted local tests ran: 77 passed, 1 SDK
test skipped. No real exchange or key used. No Mainnet, strategy/scheduler
release or independent third-party/production security review.
