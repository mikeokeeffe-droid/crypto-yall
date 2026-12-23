# Aggressive triggered-order historical review (held candidate)

Observed on virtual SOL Testnet, 2026-12-23: the 0.33 SOL long opened at
59.065 and closed at 58.462 after the 58.491 stop triggered. The independent
monitor reported a latched incident; account UI showed 0 positions/orders.
The exact stopped child was returned as filled, with isTrigger false,
triggerPx 0, triggerCondition Triggered, tif Gtc, sz 0 and a rewritten limit.
The sibling was siblingFilledCanceled and retained original trigger fields.

The new Aggressive-only child validator accepts this narrow final shape
only with original deterministic CLOID, exact ACK OID if supplied, exact
SOL/reduce-only side/type/original quantity, valid timestamps, no remaining
size, no nested or position-TPSL substitution and a positive reported
execution limit no higher than the original approved one. Every actual
closing fill still must satisfy the original approved limit. All prior
fill-chain, full size, unique OIDs, sibling terminal, independent history
cross-check and before/after flatness checks remain mandatory. Live
protective-order verification and original Daily/supervised validation
are unchanged. Raw historical evidence is persisted unchanged if a
subsequent approved lifecycle replay records it.

**This PR is deliberately not a live replacement or incident reset.**
Run the isolated, read-only candidate proof against the existing journal
and actual Testnet order/fill evidence. Then explicitly review recovery
with original incident/state/transport intact before enabling trading.
