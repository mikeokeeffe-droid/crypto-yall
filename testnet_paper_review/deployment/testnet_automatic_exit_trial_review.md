# Next supervised automatic SOL Testnet exit trial — plan only / HOLD

The completed separate supervised Testnet fixture demonstrated a full SOL
entry, two registered reduce-only protective orders, and manual close with
zero position and open orders. Both order-status records showed
reduceOnlyCanceled after that closure. **It did not demonstrate that either
exit triggered automatically.** Preserve the consumed attempt and legacy
incident; do not reset, replay or reuse its approval.

## Preconditions before a distinct future virtual-funds trial

- Independent review of the revised grouped ACK, exact public status
  reconciliation, and held broker/observer path. Verify the pinned SDK on the
  actual release host; no Mainnet, no real funds, no leverage changes.
- Resolve/review the Daily plan's existing limit-at-trigger behavior against
  the buffered exit limit in the supervised transport fixture. Triggered
  market orders with an execution limit can fail to fill in a gap. Do not
  silently change the strategy or release a sender based on this document.
- Establish continuous monitoring through the protected active-position
  checkpoint policy, actual separately commissioned notification path, and
  human readiness to inspect/cancel/close on Testnet. The held active-monitoring
  review now supports repeated verified bracket observations; it deliberately
  withholds flat heartbeats and latches on an uncertain or flat-after-active
  outcome. Commissioning, active-position notifications and terminal exit-fill
  reconciliation are still required.
- Require fresh explicit approval of a distinct bounded Testnet-only plan,
  exact manifest, immutable one-shot attempt identity and separate private
  journal. All other senders must remain disabled and independently checked.
  Do not reuse the previous consumed fixture. No scheduled bot activation.

## Evidence required for automatic exit validation

1. Confirm independent current full entry and exact two open reduce-only
   triggers using the Daily verification candidate.
2. Allow the pre-approved Testnet trigger to occur without manually closing
   or modifying the bracket. If protection becomes unknown or missing, or
   the operator cannot continue observing, the human must inspect and
   manage exposure; declare the automatic exit test incomplete. Never retry
   a consumed attempt or intentionally force the live price.
3. Record the triggered child and independently reconcile its actual exit
   fill with the original child identity, side and quantity; a triggered
   state alone is not proof of fill. If the exchange provides a distinct
   execution identity, it must be linked by supported exchange evidence.
4. Verify the other protective child is cancelled or otherwise terminal,
   and independently verify zero position and zero open orders. Preserve
   all evidence and inspect any unexplained fills or order identities.
5. A TP or SL execution only demonstrates that specific tested path. The
   other path, partial fills, market gaps, unavailable reads and unattended
   safety remain separate tests. End with HOLD pending review.

This is an acceptance checklist, not executable order code or a new trade
authorisation. The automatic exit test has not yet been run.

## Separate terminal exit evidence review

The read-only candidate `supervised_trial_exit_review.py` reconstructs
the exact approved bracket from the preserved supervised trial attempt and
response. It does not import the sender, SDK or signing key, and contains
no order submission or persistent writes. The historical review selects a
bounded 30-minute fill window from plan creation, including the initial
approval interval; an exit outside that window is not verified by this
candidate. It uses two account-wide flat snapshots and a fixed Testnet
`userFillsByTime` read (no aggregated fills or retry) together with exact
historical child identities. Reference: [Hyperliquid info endpoint](https://hyperliquid.gitbook.io/Hyperliquid-docs/for-developers/api/info-endpoint).

A full entry must reconcile with the group ACK and the fill position chain
must start at zero, reach the approved quantity, and close to zero using
one closing order. The selected protective order must have an exact matching
record and execution identity, complete linked fills, and a terminal
sibling. A trigger status alone, mixed or partial fills, a different
execution OID, duplicate fills, unrelated activity, a capped fill response
or inconsistent account views do not prove an automatic exit. If both
children were reduce-only cancelled and the full close is reconciled to
another order, the result expressly states that an automatic exit was not
verified. It cannot infer whether a human or another sender placed that
closing order. A trigger that creates a different execution ID is a HOLD
unless a future independently reviewed exchange-supported link is added.

The original preserved trial can be reviewed using the explicit
`--review-prior-trial` read-only mode on the dedicated host. That records
no new evidence files and changes no state. The previous manually closed
trade must not be replayed. A separate automatic-exit supervisor, actual
Testnet trial approval, active notifications, and deployment commissioning
remain distinct release requirements. The terminal review always retains
no trade/close authority.

On 20 December 2026 the operator's screenshot showed the PR #53 isolated
host rehearsal completing 259 tests successfully with installed SDK 0.24.0
and a successful transient service result. This supports the tested
offline code paths on that host; it is not evidence that V2 has been
commissioned, that sender exclusivity is established, or that automatic
exits execute correctly on Testnet.
