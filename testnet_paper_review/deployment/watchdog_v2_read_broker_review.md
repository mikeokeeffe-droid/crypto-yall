# V2 fixed public Testnet egress broker — HOLD

**Review candidate only / `HOLD_NOT_APPROVED`.** No service activation,
real network access, heartbeat, exchange write, trade, close, legacy incident
clearance or Mainnet use is authorised. The legacy alarm and incident remain
unchanged. Both senders remain held.

## Design

The existing V2 observer stays network-denied. A separately isolated,
non-root broker would be allowed to perform only six fixed public Testnet
reads per invocation, not arbitrary requests or a general HTTP proxy:

1. `clearinghouseState`, `openOrders`, `frontendOpenOrders`.
2. Repeat those three, in the same order, exactly once.

The repository's existing read-only `/info` implementation constructs the
fixed owner's request body. Neither the observer nor an IPC request can
supply an account, URL, host, port, path, arbitrary body, credentials,
order, or signature. The fixed host is `api.hyperliquid-testnet.xyz`, port
443, `POST /info`; there is no redirect, retry, fallback or Mainnet path.
See the [Hyperliquid API reference](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api)
and [info endpoint reference](https://hyperliquid.gitbook.io/Hyperliquid-docs/for-developers/api/info-endpoint).

The broker and observer share the supervisor-generated invocation challenge,
checkpoint binding and sequence. A strict bounded canonical JSON frame adds
only the expected read index and kind. The broker answers with bounded
public evidence bound to that exact frame, not a purported observation
receipt. The worker revalidates the response and supplies it to the existing
independent exposure inspector; the inspector still compares both account
snapshots and checks the entry/rescue journals. The alternative held
observer path has no direct-network fallback. An unexpected exposure never
becomes a successful monitoring observation or grants any trade authority.

The broker session and client reject wrong order, replay, unknown fields,
wrong invocation, malformed or oversized evidence and deadline failure.
Any ambiguous failure poisons the session; it is not automatically classified
as an eligible transport-only incident recovery. No seventh read or retry is
permitted. Framed private input/output pipes are a candidate integration seam;
no external process may supply a receipt or a general command.

## Fixed TLS boundary

The held transport resolves only the fixed Testnet hostname, rejects the
entire result set if an answer is malformed or nonpublic (including local,
private, mapped, scoped or multicast addresses), chooses one validated
numeric address and attempts one connection without fallback. TLS still
uses the fixed hostname as SNI and verifies the peer certificate and host
name, with TLS 1.2 minimum and a fixed Ubuntu CA-bundle path. No environment
proxy, key, custom endpoint or incoming URL is used. Responses are bounded
and non-200 responses are not followed. The broker has an eight-second
aggregate deadline; an external hard process timeout is also required because
DNS, pipe reads and slow peer behavior can block beyond an in-process check.

The local test suite exercises the TLS connection through mocks, not real
connections. It includes a real local six-message subprocess pipe rehearsal,
real disposable V2 ledger with the existing inspector, foreign exposure,
replayed requests/replies, deadline, prohibited destination and payload,
malformed frames, redirects, and no retry on failed connection. No account
or real network is contacted in the tests.

## Release gaps / explicit limits

- This is an application-level read restriction, **not an installed host
  network firewall or an independently authenticated egress process**. DNS
  filtering plus TLS does not establish OS egress isolation or protect
  against compromised trust roots. Do not equate static IP/CDN addresses
  with hostname/path restrictions. Full CA/dependency and resolver integrity
  must be independently reviewed.
- The held network-denied one-shot launcher remains unchanged. A reviewed
  fixed supervisor adapter must launch the separate broker and observer,
  relay their bounded private duplex frames with actual hard timeouts,
  authenticate their identities and enforce exclusive, physically bound V2
  ledger ownership. The broker must never receive the signer, trading state,
  legacy state, supervisor trust records or either heartbeat credential.
  The proposed held broker observer receives only these fixed reads; no live
  process wiring or public CLI is supplied.
- The V2 heartbeat needs a separately authenticated credential/destination,
  root-pinned legacy inequality proof, verified durable READY and isolated
  delivery path. Do not let the public broker send heartbeats.
- All remaining host, egress, notification, expiry/renewal, incident
  preservation and independent commissioning requirements are still in force.
  Do not remove any hold or install/enable real service or timer yet.
