# Aggressive virtual Testnet Phase C risk controls

Operator-confirmed fixed virtual allocation: 20 USDC, daily entry lockout
at 0.60 USDC (3%). UTC midnight resets the day, not the stop cooldown.
Charge adverse realized price differences on closing fills, positive USDC
fees on each fill, and negative SOL funding; profitable fills, fee rebates
and funding credits never refill the allowance. Read the bounded current
UTC-day public Testnet fill views and funding, compare the fills exactly
to the independently verified journal. Missing fees, foreign/unmatched
fills, stale or capped histories, invalid funding, invalid clocks and
unavailable monitoring fail closed. The exact final stop fill timestamp
starts a 60-minute cooldown. Original entries, signal rules, max notional,
bracket parameters, isolated 1x and verified reduce-only close behavior
are unchanged. Only NEW entries use the circuit breaker; an open trade's
existing exchange-native protective exits remain in place. The circuit
breaker cannot guarantee a maximum realized loss: slippage/fees/funding
on a trade already admitted can exceed the remaining allowance. No
automatic forced exit or Mainnet capability is added.

Install only with the original Phase B audit, root-measured assignments,
flatness, independent green receipt, Daily masks, disabled Aggressive
timers and absent sender approval verified. Both before and after the
unarmed sender installation, run a keyless read-only risk/monitor review.
The independent monitor's code, assignment, alert, ledger and timer are
unchanged. Previous sender source and release assignment are archived.
No approval is created or timers enabled. If installation fails, preserve
evidence and report the output; do not retry automatically.
