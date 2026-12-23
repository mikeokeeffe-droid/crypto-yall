#!/usr/bin/env bash
# One-time exclusive Testnet handoff. No resets, no real-fund endpoint.
set -euo pipefail
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply the exact reviewed release commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
stage=/opt/crypto-yall/aggressive_execution_sender_release
sdk=/opt/crypto-yall/daily_execution_sender_sdk
root=/var/lib/crypto-yall-aggressive-execution
transport="$root/aggressive-sol-testnet-transport"
signal=/var/lib/crypto-yall-aggressive-execution-signal
cfg=/etc/crypto-yall/aggressive-execution-sender
moncfg=/etc/crypto-yall/aggressive-execution-monitor
dailycfg=/etc/crypto-yall/daily-execution-sender
dailymon=/etc/crypto-yall/daily-execution-monitor
archive="$dailycfg/retired-for-aggressive"
modelunit=testnet-aggressive-execution-model
senderunit=testnet-aggressive-execution-sender
monitorunit=testnet-aggressive-execution-monitor
units=("$modelunit.service" "$modelunit.timer" "$senderunit.service" "$senderunit.timer")
old=()
for role in model sender monitor; do
  for suffix in service timer; do old+=("testnet-daily-execution-$role.$suffix"); done
done
exec 9>"$HOME/.crypto-yall-aggressive-sender-commission.lock"
flock -n 9 || { echo "HOLD: another commissioning running"; exit 2; }
check_paused() {
  for role in model sender; do
    test "$(systemctl show "testnet-daily-execution-$role.timer" -p ActiveState --value)" = inactive
    test "$(systemctl show "testnet-daily-execution-$role.timer" -p UnitFileState --value)" = disabled
    test "$(systemctl show "testnet-daily-execution-$role.service" -p ActiveState --value)" = inactive
  done
  systemctl is-active --quiet testnet-daily-execution-monitor.timer
  systemctl is-active --quiet "$monitorunit.timer"
  for u in testnet-one-shot-sender.service testnet-one-shot-sender.timer testnet-collector-offline-review.service; do
    if systemctl is-active --quiet "$u"; then echo "HOLD: prior unit active: $u"; exit 2; fi
  done
}
check_absent() {
  for p in "$stage" "$transport" "$signal" "$cfg" "$archive"; do
    sudo test ! -e "$p"; sudo test ! -L "$p"
  done
  for u in "${units[@]}"; do
    test "$(systemctl show "$u" -p LoadState --value)" = not-found
    sudo test ! -e "/etc/systemd/system/$u"; sudo test ! -L "/etc/systemd/system/$u"
  done
}
check_paused; check_absent
# Refuse unexpected installed units/drop-ins. Preserve all old unit files.
for u in "${old[@]}"; do
  test "$(systemctl show "$u" -p FragmentPath --value)" = "/etc/systemd/system/$u"
  test -z "$(systemctl show "$u" -p DropInPaths --value)"
  sudo test -f "/etc/systemd/system/$u"; sudo test ! -L "/etc/systemd/system/$u"
done
sudo /usr/bin/python3 -I -B - <<'PY'
from pathlib import Path
import stat
for n in ("/","/opt","/opt/crypto-yall","/var","/var/lib","/etc","/etc/crypto-yall",
          "/etc/systemd","/etc/systemd/system","/var/lib/crypto-yall-aggressive-execution",
          "/etc/crypto-yall/daily-execution-sender","/etc/crypto-yall/aggressive-execution-monitor",
          "/opt/crypto-yall/daily_execution_sender_sdk"):
    s=Path(n).lstat()
    assert stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
PY
tmpstage=$(sudo mktemp -d /opt/crypto-yall/.aggressive-sender.XXXXXX)
trap 'sudo rm -rf -- "$tmpstage"' EXIT
sudo chmod 0755 "$tmpstage"
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py intraday_strategy.py aggressive_strategy.py indicators.py backtester.py intraday_data_loader.py intraday_executor.py aggressive_executor.py hyperliquid_executor.py |
  sudo tar -xf - -C "$tmpstage" --no-same-owner --no-same-permissions --keep-old-files
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$tmpstage" -p UMask=0077)
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=90s "$sdk/bin/python" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
from testnet_paper_review.aggressive_sol_signal_review import original
assert original.verify_sources() is True
print("SDK:",md.version("hyperliquid-python-sdk"),flush=True)
names=["aggressive_sol_sender_bootstrap","aggressive_sol_execution_review","aggressive_sol_monitor_release","aggressive_sol_handoff_review"]
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==35
'
# The original model dependencies are in the keyless model runtime.
sudo systemd-run --wait --pipe --collect -p User=crypto-yall-model -p Group=testadmin -p ProtectHome=tmpfs   -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p PrivateNetwork=yes   -p "WorkingDirectory=$tmpstage" -p RuntimeMaxSec=60s /opt/crypto-yall/daily_signal_venv/bin/python -I -B -c '
import sys,unittest
sys.path.insert(0,".")
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromName("testnet_paper_review.test_read_only_original_intraday_signals"))
assert r.wasSuccessful() and not r.skipped and r.testsRun==9
'
# Read both prior journals and actual delivered monitor evidence before the
# operator authorizes permanent state/key/unit changes.
handoff() {
 sudo systemd-run --wait --pipe --collect --quiet "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=45s   -p "LoadCredential=daily-release.json:$dailycfg/release.json"   -p "LoadCredential=daily-approval:$dailycfg/approval"   -p "LoadCredential=daily-monitor-assignment.json:$dailymon/assignment.json"   /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review.aggressive_sol_handoff_review import main;raise SystemExit(main())'
}
verify_handoff() {
 local proof
 proof=$(handoff)
 sudo /usr/bin/python3 -I -B - "$proof" <<'PY'
import sys,json,time,hashlib,stat
from pathlib import Path
cfg=Path("/etc/crypto-yall/aggressive-execution-monitor")
def private(p):
    s=p.lstat()
    assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o077
    return p.read_bytes()
raw=private(cfg/"handoff.json");a=json.loads(raw);b=json.loads(sys.argv[1])
ma=json.loads(private(cfg/"assignment.json"))
assert ma["scope"]=="AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1" and ma["monitor_only"] is True
assert ma["handoff_sha256"]==hashlib.sha256(raw).hexdigest()
assert set(a)==set(b) and all(a[k]==b[k] for k in a if k!="observed_at_s")
assert b["result"]=="DAILY_HANDOFF_FLAT_VERIFIED" and b["may_trade"] is b["may_close"] is False
assert 0<=int(time.time())-b["observed_at_s"]<=45
print("PREVIOUS DAILY HANDOFF AND NONCE FLOOR VERIFIED")
PY
}
monitor_gate() {
 sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=40s   -p "LoadCredential=monitor-assignment.json:$moncfg/assignment.json" /usr/bin/python3 -I -B -c '
import sys,os,time,json
from pathlib import Path
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_signed_transport_review as t
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_lifecycle_review as l
a=json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"])/"monitor-assignment.json").read_text())
for _ in range(25):
    try:
        with l.ReviewJournal(m.JOURNAL) as j:
            assert j.state=="IDLE" and j.last_bar is None and len(j._events)==1
            r=t.read_monitor_gate(j,now=int(time.time()),assignment=a)
            assert r.outcome=="FLAT_VERIFIED"
        print("AGGRESSIVE INDEPENDENT MONITOR ADMISSION VERIFIED");break
    except (BlockingIOError,t.TransportHold):time.sleep(1)
else:raise SystemExit("HOLD: Aggressive monitor admission unavailable")
'
}
public_flat() {
 sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p RuntimeMaxSec=45s "$sdk/bin/python" -I -B -c '
import sys
sys.path.insert(0,".")
from testnet_paper_review import supervised_sol_testnet_trial as t
from testnet_paper_review import supervised_sol_autoexit_trial as a
with a._bounded(a.TERMINAL_BUDGET):t._snapshot()
print("PUBLIC TESTNET FLAT/FUNDED/ISOLATED 1X VERIFIED")
'
}
verify_handoff; monitor_gate; public_flat
sudo systemd-run --wait --pipe --collect -p User=testadmin -p ProtectHome=read-only   -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes   -p "WorkingDirectory=$tmpstage" -p RuntimeMaxSec=30s "$sdk/bin/python" -I -B -c '
import sys
sys.path.insert(0,".")
from testnet_paper_review.supervised_sol_autoexit_trial import _original_senders_held
_original_senders_held()
print("ORIGINAL SENDERS STILL HELD")
'
printf '%s\n' 'VIRTUAL SOL TESTNET ONLY: dedicated Aggressive 30-minute signals, 1x, 12-20 virtual USDC, one SOL long.'   'Pilot: no pyramids, no SOL shorts, no timed exit; fixed tested protection plus strategy exit.'   'Daily execution and its monitor will be disabled/masked; their files and history preserved.'   'The existing Testnet agent key will be moved intact, not copied. The old Daily check will stop pinging.'   'Keep the NEW Aggressive check enabled. Pause only the retired Daily check after successful handoff.'   'No other manual or bot orders on this account; manually inspect any protection or uncertain-fill alert.'
read -r -p 'Type ENABLE VIRTUAL AGGRESSIVE SOL AUTO to commission: ' answer
test "$answer" = 'ENABLE VIRTUAL AGGRESSIVE SOL AUTO'
check_paused; check_absent; verify_handoff; monitor_gate; public_flat
# From here on any failure is a HOLD; never rerun to overwrite partial state.
sudo mv -T -- "$tmpstage" "$stage"
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$stage" -p UMask=0077)
sudo install -d -o crypto-yall-model -g testadmin -m0750 "$signal"
sudo install -d -o testadmin -g testadmin -m0700 "$transport"
sudo install -d -o root -g root -m0700 "$cfg"
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes  -p "ReadWritePaths=$transport" -p RuntimeMaxSec=30s "$sdk/bin/python" -I -B -c '
import sys
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_signed_transport_review as t
with t.TransportLedger(t.ROOT,initialize=True):pass
print("NEW AGGRESSIVE TRANSPORT LEDGER INITIALIZED")
'
sudo /usr/bin/python3 -I -B - "$stage" "$commit" <<'PY'
import os,sys,stat,pwd,json,hashlib
from pathlib import Path
stage=Path(sys.argv[1]);sys.path.insert(0,str(stage))
from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_signed_transport_review as t
uid=pwd.getpwnam("testadmin").pw_uid
model=pwd.getpwnam(b.MODEL_USER)
def ident(p,directory=True,owner=uid,mode=None):
    return b.identity(p,uid=owner,mode=mode if mode is not None else (0o700 if directory else 0o600),directory=directory)
def private(p):
    s=p.lstat();assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o077
    return p.read_bytes()
cfg=Path("/etc/crypto-yall/aggressive-execution-sender")
moncfg=Path("/etc/crypto-yall/aggressive-execution-monitor")
raw=private(moncfg/"assignment.json");handoff=private(moncfg/"handoff.json")
ma=json.loads(raw);h=json.loads(handoff)
ji=ident(m.JOURNAL)
assert ma["scope"]=="AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1" and ma["monitor_only"] is True
assert ma["journal_identity"]==ji and ma["monitor_identity"]==ident(m.MONITOR)
assert ma["database_identity"]==ident(m.MONITOR/"monitor.sqlite3",False)
assert ma["handoff_sha256"]==hashlib.sha256(handoff).hexdigest()
assert h["result"]=="DAILY_HANDOFF_FLAT_VERIFIED" and type(h["nonce_floor"]) is int and h["nonce_floor"]>=0
assert set(p.name for p in m.JOURNAL.iterdir())=={"00000001.json"}
assert model.pw_gid==pwd.getpwnam("testadmin").pw_gid
a={"scope":b.SCOPE,"manifest":b.measure(stage),"commit":sys.argv[2],"model_uid":model.pw_uid,
   "signal_identity":ident(b.SIGNAL,owner=model.pw_uid,mode=0o750),"journal_identity":ji,
   "transport_identity":ident(t.ROOT),"transport_db_identity":ident(t.ROOT/"transport.sqlite3",False),
   "monitor_assignment_sha256":hashlib.sha256(raw).hexdigest(),"handoff_sha256":ma["handoff_sha256"],"nonce_floor":h["nonce_floor"]}
fd=os.open(cfg/"release.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:json.dump(a,f,sort_keys=True);f.flush();os.fsync(f.fileno())
fd=os.open(cfg,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
print("AGGRESSIVE VIRTUAL RELEASE ASSIGNMENT VERIFIED")
PY
cd "$stage/testnet_paper_review/deployment"
sudo systemd-analyze verify "${units[@]}"
sudo install -m0644 "${units[@]}" /etc/systemd/system/
sudo systemctl daemon-reload
# The model is keyless, and OnSuccess cannot activate unapproved sender.
sudo systemctl start "$modelunit.service"
sudo journalctl -u "$modelunit.service" -n 5 --no-pager -o cat
# The old monitor was kept active through all preflight steps. Revalidate
# both recipients before fencing the old account owner.
check_paused; verify_handoff; monitor_gate; public_flat
sudo systemctl disable --now testnet-daily-execution-monitor.timer
# Do not terminate an in-flight monitor delivery.
for i in $(seq 1 60); do
  state=$(systemctl show testnet-daily-execution-monitor.service -p ActiveState --value)
  if [ "$state" = inactive ]; then break; fi
  test "$state" = activating || test "$state" = active || test "$state" = deactivating
  sleep 1
done
for u in "${old[@]}"; do
  test "$(systemctl show "$u" -p ActiveState --value)" = inactive
  test -z "$(systemctl show "$u" -p DropInPaths --value)"
done
# Archive originals and retire approval, before any new credential exists.
sudo /usr/bin/python3 -I -B - "${old[@]}" <<'PY'
import os,sys,stat
from pathlib import Path
cfg=Path("/etc/crypto-yall/daily-execution-sender")
archive=cfg/"retired-for-aggressive"
unitdir=Path("/etc/systemd/system")
approval=cfg/"approval";key=cfg/"agent.key"
for p,mode in ((approval,0o400),(key,0o400)):
    s=p.lstat();assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode
for n in sys.argv[1:]:
    p=unitdir/n;s=p.lstat()
    assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022
archive.mkdir(mode=0o700)
os.rename(approval,archive/"approval")
for n in sys.argv[1:]:os.rename(unitdir/n,archive/n)
for p in (cfg,archive,unitdir):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
print("DAILY APPROVAL AND ORIGINAL UNIT FILES ARCHIVED")
PY
sudo systemctl mask "${old[@]}"
sudo systemctl daemon-reload
for u in "${old[@]}"; do
  test "$(systemctl show "$u" -p LoadState --value)" = masked
  test "$(systemctl show "$u" -p ActiveState --value)" = inactive
  test "$(readlink "/etc/systemd/system/$u")" = /dev/null
done
# Recheck previous lifecycle, settled transport and monitor state after the
# fence. The prior delivered observation may age, so check exact state only.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=30s   -p "LoadCredential=handoff.json:$moncfg/handoff.json" -p "LoadCredential=daily-release.json:$dailycfg/release.json"   /usr/bin/python3 -I -B -c '
import os,sys,json,sqlite3,hashlib
from pathlib import Path
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_handoff_review as h
from testnet_paper_review import daily_sol_lifecycle_review as l
from testnet_paper_review import daily_sol_monitor_service_review as m
from testnet_paper_review import daily_sol_signed_transport_review as t
p=Path(os.environ["CREDENTIALS_DIRECTORY"])
a=json.loads((p/"handoff.json").read_bytes());raw=(p/"daily-release.json").read_bytes()
assert hashlib.sha256(raw).hexdigest()==a["daily_release_sha256"]
with l.ReviewJournal(m.JOURNAL) as j:
    assert j.state=="IDLE" and m._head(j)==a["journal_head"]
    assert h.read_transport(t.ROOT,release=json.loads(raw))==(a["transport_count"],a["nonce_floor"])
    db=sqlite3.connect((m.MONITOR/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True)
    try:
        assert db.execute("SELECT pending,incident,outcome,head,journal_state FROM current").fetchall()==[(0,None,"FLAT_VERIFIED",a["journal_head"],"IDLE")]
        assert db.execute("SELECT count(*) FROM faults").fetchone()==(0,)
    finally:db.close()
print("RETIRED DAILY JOURNAL AND TRANSPORT VERIFIED")
'
monitor_gate; public_flat
# Transfer root-owned registered Testnet agent key, no duplicate or display.
# Validate the address with the already installed SDK entirely offline.
sudo "$sdk/bin/python" -I -B - "$stage" <<'PY'
import os,sys,stat,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from testnet_paper_review import supervised_sol_testnet_trial as t
from testnet_paper_review.testnet_sdk_server_client_preflight import KEY_RE
from eth_account import Account
from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
b.validate_exclusive_fence()
old=Path("/etc/crypto-yall/daily-execution-sender")
cfg=Path("/etc/crypto-yall/aggressive-execution-sender")
src=old/"agent.key";dst=cfg/"agent.key";approval=cfg/"approval"
s=src.lstat();d=cfg.lstat()
assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o400 and s.st_nlink==1 and 64<=s.st_size<=66
assert d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700 and s.st_dev==d.st_dev
assert not os.path.lexists(old/"approval") and not os.path.lexists(dst) and not os.path.lexists(approval)
try:
    raw=src.read_bytes()
    assert KEY_RE.fullmatch(raw.strip())
    wallet=Account.from_key(bytes.fromhex(raw.decode("ascii").strip().removeprefix("0x")))
    assert wallet.address.lower()==t.AGENT_ADDRESS.lower() and wallet.address.lower()!=t.TESTNET_ACCOUNT.lower()
except Exception:
    raise SystemExit("HOLD: existing Testnet agent not verified") from None
os.rename(src,dst)
for p in (old,cfg):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
print("DAILY KEY RETIRED; EXACT TESTNET AGENT TRANSFERRED")
PY
monitor_gate
# Only now issue the exact release approval. No key or send authority on
# any failed preflight. Existing review holds remain true.
sudo /usr/bin/python3 -I -B - "$stage" <<'PY'
import os,sys,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
b.validate_exclusive_fence()
cfg=Path("/etc/crypto-yall/aggressive-execution-sender")
assert (cfg/"agent.key").is_file()
raw=hashlib.sha256((cfg/"release.json").read_bytes()).hexdigest().encode("ascii")
fd=os.open(cfg/"approval",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
fd=os.open(cfg,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
print("EXACT VIRTUAL AGGRESSIVE RELEASE ARMED")
PY
sudo systemctl enable --now "$senderunit.timer" "$modelunit.timer"
sudo systemctl start "$modelunit.service"
sudo systemctl start "$senderunit.service"
sudo journalctl -u "$modelunit.service" -u "$senderunit.service" -n 12 --no-pager -o cat
systemctl list-timers "$modelunit.timer" "$senderunit.timer" "$monitorunit.timer" --full --no-pager
echo "VIRTUAL AGGRESSIVE SOL TESTNET AUTOMATION COMMISSIONED - DAILY RETIRED - MAINNET NOT ENABLED"
