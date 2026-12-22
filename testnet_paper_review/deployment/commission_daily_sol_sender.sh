#!/usr/bin/env bash
# One-time explicitly approved virtual Testnet release. No state resets.
set -euo pipefail
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply exact reviewed release commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
stage=/opt/crypto-yall/daily_execution_sender_release
sdk=/opt/crypto-yall/daily_execution_sender_sdk
venv="$HOME/crypto-yall-testnet/.venv"
root=/var/lib/crypto-yall-daily-execution
transport="$root/daily-sol-testnet-transport"
signal=/var/lib/crypto-yall-daily-execution-signal
cfg=/etc/crypto-yall/daily-execution-sender
modeluser=crypto-yall-model
oldkey="$HOME/crypto-yall-testnet-state/testnet-agent.key"
modelunit=testnet-daily-execution-model
senderunit=testnet-daily-execution-sender
units=("$modelunit.service" "$modelunit.timer" "$senderunit.service" "$senderunit.timer")
# No overwrite/repair of any prior sender state. Never reset journal/monitor.
for p in "$stage" "$sdk" "$transport" "$signal" "$cfg"; do
  sudo test ! -e "$p"
  sudo test ! -L "$p"
done
! getent passwd "$modeluser" >/dev/null
for u in "${units[@]}"; do
  sudo test ! -e "/etc/systemd/system/$u"
  sudo test ! -L "/etc/systemd/system/$u"
done
systemctl is-active --quiet testnet-daily-execution-monitor.timer
# Known prior systemd sender must be dormant and have no timer armed.
for u in testnet-one-shot-sender.service testnet-one-shot-sender.timer testnet-collector-offline-review.service; do
  if systemctl is-active --quiet "$u"; then echo "HOLD: prior unit active: $u"; exit 2; fi
done
sudo /usr/bin/python3 -I -B - <<'PY'
from pathlib import Path
import stat
for n in ("/","/opt","/opt/crypto-yall","/var","/var/lib","/etc","/etc/crypto-yall",
          "/etc/systemd","/etc/systemd/system","/var/lib/crypto-yall-daily-execution"):
    s=Path(n).lstat()
    assert stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
PY
printf '%s\n' 'VIRTUAL SOL TESTNET ONLY: 1x, at most 20 virtual USDC per entry.' \
 'Automatic completed-Daily BUY and owned reduce-only model exit; no repeat of an uncertain send.' \
 'The existing Testnet agent key will be moved intact into root-only systemd storage.' \
 'Do not use this agent from other bots/manual scripts; former key path will no longer work.' \
 'Monitor alerts require manual inspection if protection/fill is uncertain; no automatic rescue.' \
 'Confirm all other senders and manual orders on this Testnet account are idle.'
read -r -p 'Type ENABLE VIRTUAL SOL AUTO to commission: ' answer
test "$answer" = 'ENABLE VIRTUAL SOL AUTO'
sudo mkdir -m0755 "$stage"
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py strategy.py hyperliquid_executor.py data_loader.py indicators.py hmm_engine.py backtester.py |
  sudo tar -xf - -C "$stage" --no-same-owner --no-same-permissions --keep-old-files
# Copy the already verified SDK runtime, without pip/network or credentials.
test -d "$venv" && test ! -L "$venv"
sudo cp -a -- "$venv" "$sdk"
sudo chown -hR root:testadmin "$sdk"
sudo chmod -R g+rX,go-w,o-rwx "$sdk"
# Check the actual copied SDK and offline integration suites in the target sandbox.
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$stage" -p UMask=0077)
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=90s \
  "$sdk/bin/python" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
from testnet_paper_review.read_only_original_daily_sol_signal import verify_readonly_daily_model_sources
assert verify_readonly_daily_model_sources() is True
names="""daily_sol_sender_bootstrap daily_sol_sender_service_review daily_sol_signed_transport_review
daily_sol_monitor_release daily_sol_monitor_service_review daily_sol_close_evidence_review
daily_sol_lifecycle_review testnet_daily_roundtrip_review supervised_sol_testnet_trial
supervised_trial_ack_review supervised_trial_exit_review supervised_sol_autoexit_trial
supervised_sol_timed_roundtrip""".split()
s=unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names])
r=unittest.TextTestRunner().run(s)
assert r.wasSuccessful() and not r.skipped and r.testsRun==144
'
# Preserve the original journal/legacy hold. This offline check is read-only
# and validates the already registered private key locally, without printing it.
sudo systemd-run --wait --pipe --collect -p User=testadmin -p ProtectHome=read-only \
 -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes \
 -p "WorkingDirectory=$stage" -p RuntimeMaxSec=30s "$sdk/bin/python" -I -B -c '
import sys
sys.path.insert(0,".")
from testnet_paper_review.supervised_sol_autoexit_trial import _original_senders_held
from testnet_paper_review.testnet_sdk_server_client_preflight import load_local_agent
_original_senders_held()
load_local_agent()
print("PRIOR SENDER HOLDS AND TESTNET AGENT VERIFIED")
'
# Confirm actual account-wide flatness, funding, agent association and 1x.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p RuntimeMaxSec=45s \
 "$sdk/bin/python" -I -B -c '
import sys
sys.path.insert(0,".")
from testnet_paper_review import supervised_sol_testnet_trial as t
from testnet_paper_review import supervised_sol_autoexit_trial as a
with a._bounded(a.TERMINAL_BUDGET): t._snapshot()
print("PUBLIC TESTNET FLAT/FUNDED/ISOLATED 1X VERIFIED")
'
# The existing model runtime is distinct; the model OS account has no key.
sudo useradd --system --no-create-home --shell /usr/sbin/nologin --gid testadmin "$modeluser"
sudo -u "$modeluser" test -x /opt/crypto-yall/daily_signal_venv/bin/python
sudo install -d -o "$modeluser" -g testadmin -m0750 "$signal"
sudo install -d -o testadmin -g testadmin -m0700 "$transport"
sudo install -d -o root -g root -m0700 "$cfg"
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes \
 -p "ReadWritePaths=$transport" -p RuntimeMaxSec=30s "$sdk/bin/python" -I -B -c '
import sys
sys.path.insert(0,".")
from testnet_paper_review import daily_sol_signed_transport_review as t
with t.TransportLedger(t.ROOT,initialize=True):pass
print("NEW TRANSPORT LEDGER INITIALIZED")
'
# Bind the measured source, existing monitor assignment, and exact new state.
sudo /usr/bin/python3 -I -B - "$stage" "$commit" <<'PY'
import os,sys,stat,pwd,json,hashlib
from pathlib import Path
stage=Path(sys.argv[1]);sys.path.insert(0,str(stage))
from testnet_paper_review.deployment import daily_sol_sender_bootstrap as b
from testnet_paper_review import daily_sol_monitor_service_review as m
from testnet_paper_review import daily_sol_signed_transport_review as t
uid=pwd.getpwnam("testadmin").pw_uid
model=pwd.getpwnam(b.MODEL_USER)
def ident(p,directory=True,owner=uid,mode=None):
    return b.identity(p,uid=owner,mode=mode if mode is not None else (0o700 if directory else 0o600),directory=directory)
def private(p):
    s=p.lstat();assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o077
    return p.read_bytes()
cfg=Path("/etc/crypto-yall/daily-execution-sender")
raw=private(Path("/etc/crypto-yall/daily-execution-monitor/assignment.json"))
ma=json.loads(raw)
ji=ident(m.JOURNAL)
assert ma["scope"]=="DAILY_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1" and ma["monitor_only"] is True
assert ma["journal_identity"]==ji and ma["monitor_identity"]==ident(m.MONITOR)
assert ma["database_identity"]==ident(m.MONITOR/"monitor.sqlite3",False)
assert set(p.name for p in m.JOURNAL.iterdir())=={"00000001.json"}
assert model.pw_gid==pwd.getpwnam("testadmin").pw_gid
a={"scope":b.SCOPE,"manifest":b.measure(stage),"commit":sys.argv[2],"model_uid":model.pw_uid,
   "signal_identity":ident(b.SIGNAL,owner=model.pw_uid,mode=0o750),"journal_identity":ji,
   "transport_identity":ident(t.ROOT),"transport_db_identity":ident(t.ROOT/"transport.sqlite3",False),
   "monitor_assignment_sha256":hashlib.sha256(raw).hexdigest()}
fd=os.open(cfg/"release.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:json.dump(a,f,sort_keys=True);f.flush();os.fsync(f.fileno())
fd=os.open(cfg,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
print("VIRTUAL RELEASE ASSIGNMENT VERIFIED")
PY
# Evidence from the actual delivered monitor must be fresh. Allow only a
# bounded wait for its ordinary read-lock contention, with NO send or claim.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" \
 -p "LoadCredential=monitor-assignment.json:/etc/crypto-yall/daily-execution-monitor/assignment.json" \
 -p RuntimeMaxSec=40s "$sdk/bin/python" -I -B -c '
import sys,os,time,json
from pathlib import Path
sys.path.insert(0,".")
from testnet_paper_review import daily_sol_signed_transport_review as t
from testnet_paper_review import daily_sol_monitor_service_review as m
from testnet_paper_review import daily_sol_lifecycle_review as l
a=json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"])/"monitor-assignment.json").read_text())
for _ in range(25):
    try:
        with l.ReviewJournal(m.JOURNAL) as j:
            assert j.state=="IDLE"
            t.read_monitor_gate(j,now=int(time.time()),assignment=a)
        print("INDEPENDENT MONITOR ADMISSION VERIFIED");break
    except (BlockingIOError,t.TransportHold):time.sleep(1)
else:raise SystemExit("HOLD: monitor admission unavailable")
'
cd "$stage/testnet_paper_review/deployment"
sudo systemd-analyze verify "${units[@]}"
sudo install -m0644 "${units[@]}" /etc/systemd/system/
sudo systemctl daemon-reload
# Real model service verified before the sender is armed. OnSuccess cannot
# activate the sender without the still-absent approval file.
sudo systemctl start "$modelunit.service"
sudo journalctl -u "$modelunit.service" -n 5 --no-pager
# Transfer, not duplicate, the validated private key into root-only custody.
# Refuse cross-device moves, links, or preexisting files. No secret output.
sudo /usr/bin/python3 -I -B - "$oldkey" <<'PY'
import os,stat,pwd,sys,hashlib
from pathlib import Path
src=Path(sys.argv[1]);cfg=Path("/etc/crypto-yall/daily-execution-sender")
dst=cfg/"agent.key";approval=cfg/"approval";uid=pwd.getpwnam("testadmin").pw_uid
s=src.lstat();d=cfg.lstat();p=src.parent.lstat()
assert stat.S_ISREG(s.st_mode) and s.st_uid==uid and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 64<=s.st_size<=66
assert stat.S_ISDIR(p.st_mode) and p.st_uid==uid and stat.S_IMODE(p.st_mode)==0o700
assert d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700 and s.st_dev==d.st_dev
assert not os.path.lexists(dst) and not os.path.lexists(approval)
os.rename(src,dst);os.chown(dst,0,0);os.chmod(dst,0o400)
for directory in (src.parent,cfg):
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
raw=hashlib.sha256((cfg/"release.json").read_bytes()).hexdigest().encode("ascii")
fd=os.open(approval,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
fd=os.open(cfg,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
print("EXACT VIRTUAL TESTNET RELEASE ARMED; KEY IN SYSTEMD CUSTODY")
PY
# Start the repeating model and terminal-reconciliation timers ONLY after
# successful model/monitor checks and the explicit one-time approval.
sudo systemctl enable --now "$senderunit.timer" "$modelunit.timer"
sudo systemctl start "$modelunit.service"
sudo systemctl start "$senderunit.service"
sudo journalctl -u "$modelunit.service" -u "$senderunit.service" -n 12 --no-pager
systemctl list-timers "$modelunit.timer" "$senderunit.timer" testnet-daily-execution-monitor.timer --full --no-pager
echo "VIRTUAL SOL TESTNET AUTOMATION COMMISSIONED - MAINNET NOT ENABLED"
