#!/usr/bin/env bash
# Explicitly re-arm only the measured Phase C virtual Testnet release.
# Preserve independent monitor, state, old approvals and original model.
# No source install, manual order, key read by this tool, or Mainnet.
set -euo pipefail
umask 077
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply reviewed commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
base=/opt/crypto-yall
sdk="$base/daily_execution_sender_sdk/bin/python"
sender="$base/aggressive_execution_sender_release"
cfg=/etc/crypto-yall/aggressive-execution-sender
moncfg=/etc/crypto-yall/aggressive-execution-monitor
root=/var/lib/crypto-yall-aggressive-execution
monroot=/var/lib/crypto-yall-aggressive-execution-monitor
signal=/var/lib/crypto-yall-aggressive-execution-signal
u=testnet-aggressive-execution
exec 9>"$HOME/.crypto-yall-aggressive-stop-repair.lock"
flock -n 9 || { echo 'HOLD: another release operation running';exit 2; }
sudo -v
st=$(sudo mktemp -d "$base/.aggressive-restart-d.XXXXXX")
arming=0
complete=0
rootstep() {
  sudo /usr/bin/python3 -I -B "$st/testnet_paper_review/deployment/aggressive_restart_phase_d.py" "$1" "$st" "${@:2}"
}
cleanup() {
  rc=$?
  if test "$arming" = 1 && test "$complete" = 0; then
    echo 'HOLD: incomplete activation. Retiring this new approval and disabling only execution timers; independent monitor stays active.'
    rootstep revoke || echo 'HOLD: approval retirement needs inspection'
    sudo systemctl disable --now "$u-model.timer" "$u-sender.timer" || true
    echo 'Do not rerun or terminate an in-flight sender. Inspect virtual account and monitor first.'
    echo "Preserving staged evidence: $st"
  else
    sudo rm -rf -- "$st" || true
  fi
  return "$rc"
}
trap cleanup EXIT
sudo chmod 0755 "$st"
files=(testnet_paper_review signal_utils.py aggressive_strategy.py intraday_strategy.py hyperliquid_executor.py intraday_data_loader.py indicators.py intraday_executor.py aggressive_executor.py backtester.py)
git -C "$repo" archive "$commit" "${files[@]}" | sudo tar -xf - -C "$st" --no-same-owner --no-same-permissions --keep-old-files
test -z "$(sudo find "$st" ! -type d ! -type f -print -quit)"
sudo find "$st" -type d -exec chmod 0755 {} +
sudo find "$st" -type f -exec chmod 0644 {} +
rootstep preflight
sudo systemd-run --wait --pipe --collect --quiet -p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$st" -p RuntimeMaxSec=90s "$sdk" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
from testnet_paper_review.aggressive_sol_signal_review import original
assert original.verify_sources() is True
names="aggressive_restart_phase_d aggressive_sol_risk_review aggressive_stop_phase_b aggressive_stop_phase_a aggressive_sol_recovery_review aggressive_sol_triggered_exit_review aggressive_sol_execution_review daily_sol_lifecycle_review supervised_trial_exit_review aggressive_sol_monitor_release aggressive_sol_sender_bootstrap".split()
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==93
'
sudo systemd-run --wait --pipe --collect --quiet -p User=crypto-yall-model -p Group=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$st" -p RuntimeMaxSec=60s "$base/daily_signal_venv/bin/python" -I -B -c '
import sys,unittest
sys.path.insert(0,".")
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromName("testnet_paper_review.test_read_only_original_intraday_signals"))
assert r.wasSuccessful() and not r.skipped and r.testsRun==9
'
keyless_model() {
  sudo test ! -e "$cfg/approval";sudo test ! -L "$cfg/approval"
  sudo systemctl start "$u-model.service"
  # OnSuccess may queue the sender, but its approval condition is false.
  for i in $(seq 1 12); do
    state=$(systemctl show "$u-sender.service" -p ActiveState --value)
    job=$(systemctl show "$u-sender.service" -p Job --value)
    if { test "$state" = inactive || test "$state" = failed; } && { test -z "$job" || test "$job" = 0; }; then return 0;fi
    sleep 1
  done
  echo 'HOLD: sender not quiescent' >&2;return 2
}
review() {
  sudo systemd-run --unit=testnet-aggressive-restart-review --quiet --wait --pipe --collect -p User=testadmin -p Group=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$st" -p "BindReadOnlyPaths=$root $monroot $signal" -p "InaccessiblePaths=$cfg $moncfg /var/lib/crypto-yall-daily-execution /var/lib/crypto-yall-daily-execution-monitor" -p "LoadCredential=release.json:$cfg/release.json" -p "LoadCredential=monitor-assignment.json:$moncfg/assignment.json" -p RuntimeMaxSec=100s "$sdk" -I -B "$st/testnet_paper_review/deployment/aggressive_restart_phase_d_review.py"
}
keyless_model
proof=$(review)
printf '%s\n' "$proof" | "$sdk" -I -B -c '
import json,sys
a=json.load(sys.stdin)
print("PRE-ARM VERIFIED: flat account; isolated 1x; risk loss "+a["daily_loss_usdc"]+"/"+a["daily_limit_usdc"]+" virtual USDC; cooldown 0; model "+a["model_action"]+"; delivered green monitor; settled original transport.")
'
printf '%s\n' 'Phase D: authorize automatic SOL Aggressive virtual Testnet only. One long, isolated 1x, 12-20 virtual USDC; original 30-minute model and bracket.' 'Daily entry loss cutoff 0.60 virtual USDC, 60-minute stop cooldown; fresh monitor and risk evidence required. Existing open trades can exceed the loss threshold.' 'New entries only on a fresh BUY edge. No manual order, no Mainnet, no Daily restart. The existing Testnet agent remains in its protected service credential.'
read -r -p 'Type ENABLE PROTECTED AGGRESSIVE TESTNET ONLY: ' answer
test "$answer" = 'ENABLE PROTECTED AGGRESSIVE TESTNET ONLY'
rootstep preflight
# Recheck after the prompt, so sitting at the terminal cannot stale the
# admission. No approval or send is possible during these checks.
keyless_model
proof=$(review)
arming=1
rootstep arm "$proof"
# Only now can normal timer-driven virtual order processing run. No
# model signal override, forced entry, or order is placed by this script.
sudo systemctl enable --now "$u-sender.timer" "$u-model.timer"
for role in model sender monitor;do
  test "$(systemctl show "$u-$role.timer" -p ActiveState --value)" = active
  test "$(systemctl show "$u-$role.timer" -p UnitFileState --value)" = enabled
done
sudo test -f "$cfg/approval"
for role in model sender monitor;do
  for suffix in service timer;do
    test "$(systemctl show "testnet-daily-execution-$role.$suffix" -p LoadState --value)" = masked
    test "$(systemctl show "testnet-daily-execution-$role.$suffix" -p ActiveState --value)" = inactive
  done
done
systemctl list-timers "$u-model.timer" "$u-sender.timer" "$u-monitor.timer" --full --no-pager
complete=1
echo 'PHASE D COMPLETE - PROTECTED AGGRESSIVE VIRTUAL TESTNET AUTOMATION ARMED - MAINNET NOT ENABLED'
