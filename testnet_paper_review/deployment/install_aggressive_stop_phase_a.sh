#!/usr/bin/env bash
# Phase A: explicit fenced installation, keyless terminal journal append and
# independent monitor restart. Never create an approval or acknowledge a fault.
set -euo pipefail
umask 077
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply exact reviewed commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
base=/opt/crypto-yall
sdk="$base/daily_execution_sender_sdk/bin/python"
sender="$base/aggressive_execution_sender_release"
monitor="$base/aggressive_execution_monitor_release"
cfg=/etc/crypto-yall/aggressive-execution-sender
moncfg=/etc/crypto-yall/aggressive-execution-monitor
root=/var/lib/crypto-yall-aggressive-execution
monroot=/var/lib/crypto-yall-aggressive-execution-monitor
journal="$root/aggressive-sol-lifecycle-review"
transport="$root/aggressive-sol-testnet-transport"
u=testnet-aggressive-execution
exec 9>"$HOME/.crypto-yall-aggressive-stop-repair.lock"
flock -n 9 || { echo 'HOLD: another recovery running'; exit 2; }
sudo -v
ss=$(sudo mktemp -d "$base/.aggressive-repair-sender.XXXXXX")
ms=$(sudo mktemp -d "$base/.aggressive-repair-monitor.XXXXXX")
installed=0
completed=0
cleanup() {
  rc=$?
  if test "$installed" = 1 && test "$completed" = 0; then
    echo 'HOLD: phase A incomplete; attempting monitoring-only restart; sender approval remains absent'
    sudo systemctl enable --now "$u-monitor.timer" || true
  fi
  sudo rm -rf -- "$ss" "$ms" || true
  return "$rc"
}
trap cleanup EXIT
for p in "$ss" "$ms"; do sudo chmod 0755 "$p"; done
files=(testnet_paper_review signal_utils.py aggressive_strategy.py intraday_strategy.py hyperliquid_executor.py intraday_data_loader.py indicators.py intraday_executor.py aggressive_executor.py backtester.py)
git -C "$repo" archive "$commit" "${files[@]}" | sudo tar -xf - -C "$ss" --no-same-owner --no-same-permissions --keep-old-files
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py | sudo tar -xf - -C "$ms" --no-same-owner --no-same-permissions --keep-old-files
# Normalize staged source only. Never change permissions of installed state.
for p in "$ss" "$ms"; do
  test -z "$(sudo find "$p" ! -type d ! -type f -print -quit)"
  sudo find "$p" -type d -exec chmod 0755 {} +
  sudo find "$p" -type f -exec chmod 0644 {} +
done
rootstep() {
  sudo /usr/bin/python3 -I -B "$ss/testnet_paper_review/deployment/aggressive_stop_install_phase_a.py" "$1" "$ss" "$ms" "$commit"
}
rootstep preflight
sudo systemd-run --wait --pipe --collect --quiet -p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$ss" -p RuntimeMaxSec=90s "$sdk" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
from testnet_paper_review.aggressive_sol_signal_review import original
assert original.verify_sources() is True
names="aggressive_stop_phase_a aggressive_sol_recovery_review aggressive_sol_triggered_exit_review aggressive_sol_execution_review daily_sol_lifecycle_review supervised_trial_exit_review aggressive_sol_monitor_release aggressive_sol_sender_bootstrap".split()
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==76
'
printf '%s\n' 'Phase A only: disable Aggressive model/sender; archive current approval, install verified repair, record verified closed trade and bring monitor back while its original incident remains latched.' 'No order, signing-key read, approval creation, fault reset, mainnet, or strategy setting change. If any step fails after approval retirement, STOP and report output; do not rerun.'
read -r -p 'Type INSTALL AGGRESSIVE REPAIR ONLY: ' answer
test "$answer" = 'INSTALL AGGRESSIVE REPAIR ONLY'
rootstep preflight
# Stop timers, not any in-flight oneshot. Model OnSuccess may trigger sender;
# wait for both to drain before retiring the approval.
wait_end() {
  for i in $(seq 1 150); do
    state=$(systemctl show "$1.service" -p ActiveState --value)
    job=$(systemctl show "$1.service" -p Job --value)
    if { test "$state" = inactive || test "$state" = failed; } && { test -z "$job" || test "$job" = 0; }; then return 0; fi
    sleep 1
  done
  echo "HOLD: service did not drain: $1";return 2
}
sudo systemctl disable --now "$u-model.timer" "$u-sender.timer"
wait_end "$u-model"; wait_end "$u-sender"
rootstep retire
sudo test ! -e "$cfg/approval"; sudo test ! -L "$cfg/approval"
sudo systemctl disable --now "$u-monitor.timer"
wait_end "$u-monitor"
rootstep install
installed=1
# Both previous source trees and original assignments are archived;
# the agent, heartbeat URL, monitor DB, transport and journal identities are unchanged.
# Give this transient unit only the new assignments, never any agent key / alert credential.
sudo systemd-run --unit=testnet-aggressive-stop-reconcile --wait --pipe --collect -p User=testadmin -p Group=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$sender" -p "ReadWritePaths=$journal" -p "BindReadOnlyPaths=$transport $monroot" -p "InaccessiblePaths=$cfg $moncfg /var/lib/crypto-yall-daily-execution /var/lib/crypto-yall-daily-execution-monitor" -p "LoadCredential=release.json:$cfg/release.json" -p "LoadCredential=monitor-assignment.json:$moncfg/assignment.json" -p RuntimeMaxSec=70s "$sdk" -I -B "$sender/testnet_paper_review/deployment/aggressive_stop_reconcile_phase_a.py"
sudo test ! -e "$cfg/approval"; sudo test ! -L "$cfg/approval"
sudo systemctl enable --now "$u-monitor.timer"
sudo systemctl start "$u-monitor.service" || true  # Existing latched failure is expected.
# Require a fresh real delivered FLAT observation with the old incident still latched.
cd "$sender"
/usr/bin/python3 -I -B - <<'PY'
import sys,time,sqlite3
from contextlib import closing
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_lifecycle_review as l
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_recovery_review as r
for _ in range(35):
    try:
        with l.ReviewJournal(m.JOURNAL) as j,closing(sqlite3.connect((m.MONITOR/'monitor.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            assert j.state=='IDLE' and len(j._events)==4
            faults=r._faults(db);assert len(faults)==1 and not r._has_recovery(db);r._terminal(j,faults[0])
            p,inc,out,head,state,obs=db.execute('SELECT pending,incident,outcome,head,journal_state,observed FROM current WHERE id=1').fetchone()
            if p==0 and inc==r.REASON and out=='FLAT_VERIFIED' and state=='IDLE' and head==m._head(j) and type(obs) is int and 0<=int(time.time())-obs<=45:
                print('REAL MONITOR FLAT OBSERVATION DELIVERED - ORIGINAL FAULT STILL LATCHED'); break
    except BlockingIOError:pass
    time.sleep(1)
else:raise SystemExit('HOLD: fresh latched flat monitor receipt unavailable')
PY
for role in model sender; do
  test "$(systemctl show "$u-$role.timer" -p ActiveState --value)" = inactive
  test "$(systemctl show "$u-$role.timer" -p UnitFileState --value)" = disabled
 done
systemctl is-active --quiet "$u-monitor.timer"
sudo test ! -e "$cfg/approval"; sudo test ! -L "$cfg/approval"
completed=1
echo 'PHASE A COMPLETE - TRADE AUTHORITY WITHHELD - ORIGINAL FAULT PRESERVED'
