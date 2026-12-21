# Monitor-only operational commissioning (virtual Testnet)

This change activates only a continuous public-read monitor, NOT a sender.
It requires explicit operator installation and an independently tested
distinct Healthchecks notification check. No real entry, close, cancellation,
secret signing key, mainnet transport or automated emergency rescue exists here.

Before running the commissioning script, verify the new check has delivered
failure, recovery and missed-heartbeat alerts. Keep its private URL in the
root-owned mode-0600 check.url. The existing legacy/V2 URLs and watchdogs are
not changed. The separately installed read-only Daily review stays enabled.

After fetching the exact candidate commit in the existing review clone,
the operator runs the pinned commissioning script as testadmin, supplying the
exact fetched commit. The script refuses any preexisting release destination,
state directories, assignment or unit files (including dangling symlinks).
It stages the committed tree plus signal_utils.py in a root-owned path,
runs 120 tests with the actual pinned SDK and no network, independently checks
flatness using public Testnet reads, explicitly initializes new review-only
journal and monitor state, then binds state and credential identities in a
root-owned assignment. Finally it installs and starts only the monitor
oneshot, and enables the 15-second-after-inactivity timer only after a
successful first observation. Interrupted provisioning must be reviewed;
there is no automatic reset or retry. A failed service/start or broken
heartbeat is externally detectable. It is not proof of notification delivery.

On each run the stdlib bootstrap checks the root-owned source tree against
the assignment manifest before importing package code; credentials are
delivered through systemd, home directories hidden, execution journal
mounted read-only, and only the monitor ledger writable. Latches persist
across runs. Never clear or recreate state to dismiss an incident.
The service and any future sender run under the same testadmin account
unless a separate operating-system trust boundary is commissioned.
Inode and manifest binding do not prove rollback resistance or protect
against an administrator; monitor receipts are not release approval.
No unattended order sender or emergency action may be enabled from this release.

## systemd ACL compatibility repair

The first host start rejected systemd's credential mount. VPS diagnostics
showed a root-owned 0440 file on a read-only mount with a POSIX ACL granting
read to testadmin only (no owning-group or other access). The parser now
requires a read-only mount and either exclusive owner read mode or exactly
that ACL including a matching numeric service UID. It rejects extra users,
group access and writable mounts. The targeted repair script tests the
actual credential mount under an offline transient process. It preserves
the original release directory, assignment and pristine monitor/journal
state, requires the disabled timer and failed first unit, and does not
proceed if any incident or completed cycle was recorded. No permission
changes to the original credentials are performed.
