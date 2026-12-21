# Third distinct supervised virtual Testnet operator candidate — held

On 21 December 2026 at 19:35 UTC, the operator's isolated cleanup review
of the second attempt reported `POST_TRIAL_OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT`,
exit size 0.34 SOL, zero positions and open orders. At 19:37 UTC, the
root-owned PR 57 preview completed in a restricted read-only service. It
showed 0.34 SOL, 19.43100 virtual USDC planned notional, reference 56.865,
entry cap 57.150, TP trigger 57.207, SL trigger 56.637, and review-only HOLD.
That historic preview is not a reusable approval; it expires in 60 seconds.

The operator is not currently available for the required supervision.
The new independent operator adapter has REVIEW_HOLD=True, including the
direct submit helper. It MUST NOT be executed or released now. Its
preview-only sibling and earlier source holds remain unchanged. The two
consumed directories may never be reset or overwritten.

A later distinct interactive release would require fresh operator
readiness, host tests, verified immutable staging/manifest, SDK 0.24.0,
two prior closure proofs, checked evidence digests, original sender holds,
fresh account flatness/isolated 1x, a newly generated exact closer plan,
and a matching approval phrase entered by the operator. Plan expiry and
quote/asset drift checks precede signing; only the fixed Testnet agent,
endpoint, and Testnet signature domain are allowed. The exclusive
third attempt directory is persisted before signing; a rejected or
uncertain request is consumed and must never be retried. There is no
unattended execution, close/cancel request, rescue, or scheduler.

Distances are +0.6% / -0.4% from the reference, not the actual fill; the
entry cap, explicit 3% protective execution limit buffers, and 20 virtual
USDC maximum planned notional remain. These are fixture settings, not a
strategy recommendation. Trigger or fill is not guaranteed. The monitor
observes only for at most 30 minutes from plan creation, with manual
inspection/management on missing protection or a deadline. An explicit
read-only manual cleanup review can classify a later unrelated full
closing fill but never an automatic exit. No V2 watchdog commissioning,
independent third-party review, or production/Mainnet release.

64 offline tests passed across the supervised operator, preview, ACK and
exit modules, including fake transport and persistent one-use failure
cases. No real signer or exchange request was used by these tests.
