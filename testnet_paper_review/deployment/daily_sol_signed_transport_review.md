# Held actual Daily SOL signed Testnet transport

PR66 has commissioned the separate continuous monitor. This candidate
adds the real transport adapter but does NOT install or enable any sender.
No private key was accessed, no signature created with a real agent, and
no exchange order was submitted during its development.

- The sender's gate reads the monitor SQLite state in query-only mode, with
  the assigned lifecycle/monitor/database identities, no pending observation
  or incident, matching exact journal head and state, and a fresh delivered
  success receipt. The future sender's assignment must be separately
  root-provisioned; the sender must never receive the monitor's ping URL
  or be able to modify its database.
- Exact lifecycle entry or model-exit claims bind the immediately preceding
  monitor admission evidence. The wire is reconstructed in SDK field order
  and compared to the durable lifecycle record. Only the reviewed SOL
  bracket or exact owned-position reduce-only IOC close is supported.
- A separate private transport SQLite ledger commits the intent identity,
  exact ordered wire digest, lifecycle head, unique increasing nonce and
  short expiry BEFORE loading a key, signing or posting. It records
  the raw response and requires a subsequent matching durable exact
  lifecycle ACK before marking the receipt acknowledged. No signature is
  persisted. Unknown, rejected, interrupted, expired and incomplete sends
  remain consumed and block future transport. There is no automatic retry
  or terminal reclassification of a missing ACK.
- Real wrapper uses pinned hyperliquid-python-sdk 0.24.0, exact Testnet
  host, sign_l1_action(..., is_mainnet=False) and the existing fixed
  Testnet HTTPS POST. No endpoint selection, credential in arguments/env,
  mainnet, transfer, leverage change, or generic exchange actions.
  The required future key is a service-specific systemd credential,
  validated against exact root/readonly ACL and known agent address.
  The wrapper is independently hard-held with no send CLI.
- The trial size stays the existing 12–20 virtual-USDC worst-case entry
  shape, with isolated 1x account preflight to be bound by the real
  coordinator. No new strategy rule or fixed timed exit is introduced.

References:
https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/nonces-and-api-wallets
https://hyperliquid.gitbook.io/Hyperliquid-docs/for-developers/api/exchange-endpoint
https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api

Still required: source-pinned operational coordinator / genuine fresh-model
and account snapshot path, exclusive API-agent access on the host (including
legacy sender/agent inventory), trusted sender UID/credentials, independent
monitor read-only bind, durable transport-state assignment and rollback
boundary, bounded monitor lock/cycle behavior, fault/partial-fill manual
recovery procedure and separate release review. A stop or limit can fail
to fill; no autonomous emergency rescue is promised. No unattended Testnet
order sender is activated by this change. Legacy watchdog and existing
monitor/timers remain untouched.
