# Exclusive Aggressive SOL Testnet commissioning

The existing Aggressive monitoring release must already have delivered its
separate Healthchecks failure, recovery and missed-heartbeat notifications.
Commission only if Daily sender/model timers are disabled, the account is
flat, both monitors have fresh delivered flat receipts, and all old claims
are settled. The operator must explicitly approve the virtual pilot.

- Original pinned Aggressive completed 30-minute signals, SOL long only.
- Model is keyless, under crypto-yall-model. It evaluates at +1 minute and
  every 3 minutes thereafter to tolerate delayed completed candles; the
  sender is triggered on model success and checks terminal proof every 60s.
- Entry only on a fresh BUY edge, no synchronization into existing long
  signals. One position, isolated 1x, 12–20 virtual USDC notional. Original
  model exit, protective bracket (+2%/-1%, buffered limit), no timed exit.
  No pyramid or SOL short orders. Natural protective fills are reconciled
  from exact crosschecked public proof. These are pilot bounds, not a claim
  of profitable execution or full legacy-strategy parity.
- The previous Daily sender, model and monitor systemd units are archived
  and masked, Daily approval retired, and existing root-only Testnet agent
  transferred rather than copied. Prior source, state and logs are retained.
  Old Daily Healthchecks will stop receiving pings; pause ONLY that retired
  check after the handoff, not the Aggressive check.
- Bind exact monitor assignment, handoff proof, source manifest, private
  journal and transport identities. Require each nonce to exceed the
  final previous Daily nonce and every previous Aggressive nonce. No key
  access or signing before exact durable claim and fresh monitor evidence.
- Monitor and sender have separate processes/mounts, but share testadmin
  UID. The root-owned approval/fence is not a defense against root rollback
  or a user intentionally trading manually on the same account.
- If any irreversible stage fails, do not rerun or delete state. Inspect
  the new/old units, approval presence and state privately. If the sender
  reports an uncertain claim, do not retry an order. Inspect the Testnet
  account and monitor alert. No automatic rescue and no Mainnet path.

This draft requires the VPS runtime tests (35 SDK-side, 9 model-side, no
skips) and actual host checks before the automation can be commissioned.
The one SDK-dependent local test is skipped when the SDK is absent.
