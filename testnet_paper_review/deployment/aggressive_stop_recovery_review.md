# First Aggressive stop incident: held recovery candidate

The operator's 24 December host proof passed all 54 tests and verified the
0.33 SOL stop, zero positions/orders, and no authority. The installed monitor
latch is deliberately not resettable; the former sender gate rejects any fault.

This candidate supports only the first protective STOP incident: four exact
journal records, original matched entry claim and settled transport ACK, full
independent terminal proof, one fault of the exact reason within 120 seconds
of the completed exit, a fresh delivered flat-but-latched monitor observation,
and explicit exact receipt approval. The operation appends one audit record
in the existing monitor DB, preserves its original fault and journal, and
invalidates admission freshness. A later delivered independent green cycle
and a root-provisioned monitor assignment with the exact receipt SHA-256
are mandatory for any subsequent sender admission. New fault, unverified
exposure, uncertain send, stale or malformed evidence, absent assignment,
wrong receipt, and recovery repetition all hold. No auto recovery, signer,
key access, unit mutation or new live approval is provided here.

Run `review_aggressive_stop_recovery.sh` only as a **shadow review**. It copies
the locked verified journal and SQLite read-only snapshots, verifies actual
public Testnet closure again and exercises the recovery against those
copies, then removes only its own temporary directory. The simulated red
and green delivery are NOT real Healthchecks alerts. It does not prove root
assignment/nonce floor, real alert delivery or deployment readiness. A future
explicit operator release must fence the send-capable services, validate old
manifests, root assignments, nonce floor, actual state identities and units,
install measured sources on both sides, preserve original records, append
actual terminal evidence and independently verify the real flat monitor
cycle before issuing a narrowly bound recovery receipt and new approval.
Do not rerun the original commissioning installer or delete fault rows.
