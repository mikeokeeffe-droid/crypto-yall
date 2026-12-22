# Daily SOL virtual Testnet scheduler integration (held)

The scheduler now connects the original completed-candle model and real
Testnet SDK transport. It does not use a 60-second exit as a strategy rule.
That policy was solely a previously verified Testnet round-trip fixture.

* IDLE: a verified, unconsumed Daily BUY must pass two real flat/funded,
  isolated-1x snapshots, exact quote drift checks, and the independent
  monitor's delivered fresh receipt before its durable journal claim.
  All other signals remain flat. The prior 12–20 virtual-USDC bounds remain.
* WATCHING: continue holding an exactly protected owned long while the
  original model remains long. When the completed candle indicates flat,
  independently confirm the exact owned bracket and fresh quote; commit the
  exit decision and exact reduce-only IOC wire before the one signed send.
* Natural protective fills and acknowledged model closes are reconciled
  from independently collected exact terminal order and fill proofs before
  a new entry becomes eligible. The same bar cannot reenter after a close.
* An entry/exit claim with unknown send outcome never retries. A stale
  monitor receipt, contested lock, stale model, changed head, unverified
  position, or mismatched proof cannot authorize a send. No automatic rescue.
* Model computation and public exchange reads occur outside the lifecycle
  journal lock. The short final claim/send transaction binds the exact
  unchanged state and a fresh delivered receipt to the wire. The monitor
  remains independent; a contested lock can defer admission. Exchange
  protection and IOC execution cannot guarantee a fill.

No changes to the running monitor, existing read-only review timers, legacy
incidents, or prior consumed trial directories. No new key, install, or timer
is enabled from this review branch. Both release holds are true; there is
no executable order sender CLI. The next deployment must bind the actual
SDK and model runtimes, root-owned code manifest, state/DB identities and the
exclusive separate Testnet signer, independently isolate the model from the
credential mount, and prove admission under real monitor scheduling. The
model/source freshness contract remains 15 seconds. A scheduled attempt
may safely defer before recording any claim, but must never repeat an
already-claimed transport action. A read-only check on the actual VPS is
required before activation. Tests are offline unless explicitly doing a
public read, and do not place orders or modify an exchange account.

The existing same-UID monitor is not resistant to privileged rollback.
No mainnet code path or permission is introduced.
