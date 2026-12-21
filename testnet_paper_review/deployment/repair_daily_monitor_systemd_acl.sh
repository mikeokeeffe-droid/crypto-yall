#!/usr/bin/env bash
# One-time targeted repair for the systemd ACL rejected by the first
# monitor-only release. Preserve the original state and assignment backup.
set -euo pipefail
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply reviewed ACL-fix commit}"
oldcommit=3ca1576079786bd4a3021b3692115ef60817bca2
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
stage=/opt/crypto-yall/daily_execution_monitor_release
cfg=/etc/crypto-yall/daily-execution-monitor
unit=testnet-daily-execution-monitor
test "$(systemctl is-enabled "$unit.timer")" = disabled
test "$(systemctl show "$unit.service" -p ActiveState --value)" = failed
sudo test ! -e "$stage.pre-acl-fix"
sudo test ! -e "$cfg/assignment.json.pre-acl-fix"
next=$(sudo mktemp -d "$stage.next.XXXXXX")
sudo chmod 0755 "$next"
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py |
  sudo tar -xf - -C "$next" --no-same-owner --no-same-permissions --keep-old-files
measure() { (cd "$1"; LC_ALL=C find . -type f -print0 | LC_ALL=C sort -z | LC_ALL=C xargs -0 sha256sum | sha256sum | cut -d' ' -f1); }
before=$(measure "$stage")
after=$(measure "$next")
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p PrivateNetwork=yes -p "WorkingDirectory=$next" -p UMask=0077)
venv="$HOME/crypto-yall-testnet/.venv"
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p "BindReadOnlyPaths=$venv" -p RuntimeMaxSec=90s "$venv/bin/python" -I -B -c '
import sys,unittest,importlib.metadata
sys.path.insert(0,".")
assert importlib.metadata.version("hyperliquid-python-sdk")=="0.24.0"
loader=unittest.TestLoader()
suite=loader.discover("testnet_paper_review",pattern="test_daily_sol_*review.py")
for name in "test_daily_sol_monitor_release test_testnet_daily_roundtrip_review test_supervised_sol_testnet_trial test_supervised_trial_ack_review test_supervised_trial_exit_review test_supervised_sol_autoexit_trial test_supervised_sol_timed_roundtrip".split():
    suite.addTests(loader.loadTestsFromName("testnet_paper_review."+name))
r=unittest.TextTestRunner().run(suite)
assert r.wasSuccessful() and not r.skipped and r.testsRun==120
'
# Actual systemd credential delivery under the new strict ACL parser.
# This diagnostic transient unit never reads/sends a trading key; no network.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" \
-p "LoadCredential=assignment.json:$cfg/assignment.json" \
-p "LoadCredential=check-url:$cfg/check.url" \
/usr/bin/python3 -I -B -c '
import sys,os,json,hashlib
from pathlib import Path
sys.path.insert(0,".")
from testnet_paper_review.deployment import daily_sol_monitor_bootstrap as b
b.CREDENTIALS=Path(os.environ["CREDENTIALS_DIRECTORY"])
a=json.loads(b.credential("assignment.json"))
u=b.credential("check-url")
assert a["check_sha256"]==hashlib.sha256(u.encode("ascii")).hexdigest()
print("SYSTEMD CREDENTIAL ACL VERIFIED")
'
# Only the first unstarted, pristine monitor may take this upgrade. No
# incident history or previous order evidence is removed or rewritten.
sudo /usr/bin/python3 -I -B - "$stage" "$next" "$before" "$after" "$oldcommit" "$commit" <<'PY2'
import hashlib,json,os,pwd,sqlite3,stat,sys
from pathlib import Path
stage,nextstage=map(Path,sys.argv[1:3])
before,after,oldcommit,commit=sys.argv[3:]
cfg=Path("/etc/crypto-yall/daily-execution-monitor")
assign=cfg/"assignment.json"
monitor=Path("/var/lib/crypto-yall-daily-execution-monitor")
journal=Path("/var/lib/crypto-yall-daily-execution/daily-sol-lifecycle-review")
uid=pwd.getpwnam("testadmin").pw_uid
def identity(p,directory,owner,mode):
    s=p.lstat()
    assert (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
    assert s.st_uid==owner and stat.S_IMODE(s.st_mode)==mode
    assert directory or s.st_nlink==1
    return [s.st_dev,s.st_ino]
identity(stage,True,0,0o755)
identity(nextstage,True,0,0o755)
identity(cfg,True,0,0o700)
identity(assign,False,0,0o600)
identity(cfg/"check.url",False,0,0o600)
a=json.loads(assign.read_text())
assert a["scope"]=="DAILY_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1" and a["monitor_only"] is True
assert a["release_commit"]==oldcommit and a["manifest_sha256"]==before
assert a["check_sha256"]==hashlib.sha256((cfg/"check.url").read_text().strip().encode("ascii")).hexdigest()
assert a["journal_identity"]==identity(journal,True,uid,0o700)
assert a["monitor_identity"]==identity(monitor,True,uid,0o700)
dbpath=monitor/"monitor.sqlite3"
assert a["database_identity"]==identity(dbpath,False,uid,0o600)
assert set(p.name for p in journal.iterdir())=={"00000001.json"}
assert set(p.name for p in monitor.iterdir())=={"monitor.sqlite3"}
db=sqlite3.connect(dbpath.as_uri()+"?mode=ro&immutable=1",uri=True)
try:
    assert db.execute("PRAGMA quick_check").fetchall()==[("ok",)]
    assert db.execute("SELECT pending,incident,outcome,last_good,head,journal_state,transition_since,observed FROM current").fetchall()==[(0,None,None,None,None,None,None,None)]
    assert db.execute("SELECT count(*) FROM faults").fetchone()==(0,)
finally:db.close()
def write_new(p,raw):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
write_new(cfg/"assignment.json.pre-acl-fix",assign.read_bytes())
a.update(manifest_sha256=after,release_commit=commit)
new=cfg/"assignment.json.acl-fix-new"
write_new(new,json.dumps(a,sort_keys=True).encode("ascii"))
backup=Path(str(stage)+".pre-acl-fix")
assert not os.path.lexists(backup)
os.rename(stage,backup)
os.rename(nextstage,stage)
os.replace(new,assign)
for directory in (stage.parent,cfg):
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
print("ACL FIX STAGED; ORIGINAL JOURNAL AND MONITOR DATABASE PRESERVED")
PY2
if ! sudo systemctl start "$unit.service"; then
    sudo journalctl -u "$unit.service" -n 15 --no-pager
    exit 1
fi
sudo journalctl -u "$unit.service" -n 8 --no-pager
sudo systemctl enable --now "$unit.timer"
systemctl list-timers "$unit.timer" --no-pager --full
echo "MONITOR ONLY - NO TRADE AUTHORITY"
