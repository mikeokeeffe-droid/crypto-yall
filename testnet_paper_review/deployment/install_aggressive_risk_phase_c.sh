#!/usr/bin/env bash
# Install an unapproved risk-controlled Aggressive Testnet sender. No
# approval creation, monitor restart, key read, model launch or order.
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
exec 9>"$HOME/.crypto-yall-aggressive-stop-repair.lock"
flock -n 9 || { echo 'HOLD: another release operation running';exit 2; }
sudo -v
st=$(sudo mktemp -d "$base/.aggressive-risk-c.XXXXXX")
install_started=0
complete=0
cleanup() {
  rc=$?
  if test "$install_started" = 1 && test "$complete" = 0; then
    echo 'HOLD: installation attempted; no sender approval was created. Preserve state, do not rerun.'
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
rootstep() {
  sudo /usr/bin/python3 -I -B "$st/testnet_paper_review/deployment/aggressive_risk_install_phase_c.py" "$1" "$st" "$commit"
}
rootstep preflight
sudo systemd-run --wait --pipe --collect --quiet -p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$st" -p RuntimeMaxSec=90s "$sdk" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
from testnet_paper_review.aggressive_sol_signal_review import original
assert original.verify_sources() is True
names="aggressive_sol_risk_review aggressive_stop_phase_b aggressive_stop_phase_a aggressive_sol_recovery_review aggressive_sol_triggered_exit_review aggressive_sol_execution_review daily_sol_lifecycle_review supervised_trial_exit_review aggressive_sol_monitor_release aggressive_sol_sender_bootstrap".split()
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==89
'
review() {
  sudo systemd-run --unit=testnet-aggressive-risk-review --wait --pipe --collect -p User=testadmin -p Group=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$1" -p "BindReadOnlyPaths=$root $monroot" -p "InaccessiblePaths=$cfg $moncfg /var/lib/crypto-yall-daily-execution /var/lib/crypto-yall-daily-execution-monitor" -p "LoadCredential=release.json:$cfg/release.json" -p "LoadCredential=monitor-assignment.json:$moncfg/assignment.json" -p RuntimeMaxSec=75s "$sdk" -I -B "$1/testnet_paper_review/deployment/aggressive_risk_phase_c_review.py"
}
review "$st"
printf '%s\n' 'Phase C: install the $0.60 UTC daily entry lockout and 60-minute stop cooldown; keep Aggressive sender/model disabled and retain the independent monitor.' 'No signing key, order, approval, Mainnet or strategy parameter change. The loss gate does not guarantee a maximum realized loss on an existing open trade.'
read -r -p 'Type INSTALL AGGRESSIVE SAFETY ONLY: ' answer
test "$answer" = 'INSTALL AGGRESSIVE SAFETY ONLY'
rootstep preflight
install_started=1
rootstep install
review "$sender"
sudo test ! -e "$cfg/approval";sudo test ! -L "$cfg/approval"
for role in sender model;do
  test "$(systemctl show "testnet-aggressive-execution-$role.timer" -p ActiveState --value)" = inactive
  test "$(systemctl show "testnet-aggressive-execution-$role.timer" -p UnitFileState --value)" = disabled
done
systemctl is-active --quiet testnet-aggressive-execution-monitor.timer
complete=1
echo 'PHASE C COMPLETE - RISK GATES INSTALLED - GREEN MONITOR - TRADING AUTHORITY WITHHELD'
