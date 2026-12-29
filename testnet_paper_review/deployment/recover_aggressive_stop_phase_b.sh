#!/usr/bin/env bash
# Phase B only: explicit operator acknowledgement of the verified first stop.
# No approval creation, model/sender start, signing key access or new orders.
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
cfg=/etc/crypto-yall/aggressive-execution-sender
moncfg=/etc/crypto-yall/aggressive-execution-monitor
root=/var/lib/crypto-yall-aggressive-execution
monroot=/var/lib/crypto-yall-aggressive-execution-monitor
u=testnet-aggressive-execution
exec 9>"$HOME/.crypto-yall-aggressive-stop-repair.lock"
flock -n 9 || { echo 'HOLD: another recovery running'; exit 2; }
sudo -v
st=$(sudo mktemp -d "$base/.aggressive-repair-b.XXXXXX")
paused=0
completed=0
cleanup() {
  rc=$?
  if test "$paused" = 1 && test "$completed" = 0; then
    echo 'HOLD: Phase B incomplete; do not rerun. Sender approval remains absent.'
    echo "Preserving staged authorization and source: $st"
    sudo systemctl enable --now "$u-monitor.timer" || true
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
  sudo /usr/bin/python3 -I -B "$st/testnet_paper_review/deployment/aggressive_stop_bind_phase_b.py" "$1" "$st"
}
rootstep preflight
sudo systemd-run --wait --pipe --collect --quiet -p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$st" -p RuntimeMaxSec=90s "$sdk" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
from testnet_paper_review.aggressive_sol_signal_review import original
assert original.verify_sources() is True
names="aggressive_stop_phase_b aggressive_stop_phase_a aggressive_sol_recovery_review aggressive_sol_triggered_exit_review aggressive_sol_execution_review daily_sol_lifecycle_review supervised_trial_exit_review aggressive_sol_monitor_release aggressive_sol_sender_bootstrap".split()
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==80
'
printf '%s\n' 'Phase B only: acknowledge the exact verified stop incident, retain the original audit, and require a fresh real green alert delivery.' 'No trade approval, model/sender restart, key read, strategy change or Mainnet. Stop and report any failure; do not rerun after acknowledgement.'
read -r -p 'Type ACKNOWLEDGE VERIFIED AGGRESSIVE STOP: ' answer
test "$answer" = 'ACKNOWLEDGE VERIFIED AGGRESSIVE STOP'
rootstep preflight
sudo systemctl start "$u-monitor.service" || true # The original latched red exit is expected.
paused=1
sudo systemctl disable --now "$u-monitor.timer"
drained=0
for i in $(seq 1 70); do
  state=$(systemctl show "$u-monitor.service" -p ActiveState --value)
  job=$(systemctl show "$u-monitor.service" -p Job --value)
  if { test "$state" = inactive || test "$state" = failed; } && { test -z "$job" || test "$job" = 0; }; then drained=1;break;fi
  sleep 1
done
test "$drained" = 1
rootstep authorize
common=(--wait --pipe --collect -p User=testadmin -p Group=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p UMask=0077 -p "WorkingDirectory=$sender" -p "InaccessiblePaths=$cfg $moncfg /var/lib/crypto-yall-daily-execution /var/lib/crypto-yall-daily-execution-monitor" -p "LoadCredential=release.json:$cfg/release.json" -p "LoadCredential=monitor-assignment.json:$moncfg/assignment.json" -p RuntimeMaxSec=70s)
sudo systemd-run --unit=testnet-aggressive-stop-ack "${common[@]}" -p "ReadWritePaths=$monroot" -p "BindReadOnlyPaths=$root" -p "LoadCredential=phase-b-authorization.json:$st/phase-b-authorization.json" "$sdk" -I -B "$st/testnet_paper_review/deployment/aggressive_stop_ack_phase_b.py" ack
rootstep bind
sudo test ! -e "$cfg/approval"; sudo test ! -L "$cfg/approval"
sudo systemctl enable --now "$u-monitor.timer"
sudo systemctl start "$u-monitor.service"
sudo systemd-run --unit=testnet-aggressive-stop-recovery-gate "${common[@]}" -p "BindReadOnlyPaths=$root $monroot" -p PrivateNetwork=yes "$sdk" -I -B "$st/testnet_paper_review/deployment/aggressive_stop_ack_phase_b.py" gate
for role in model sender; do
  test "$(systemctl show "$u-$role.timer" -p ActiveState --value)" = inactive
  test "$(systemctl show "$u-$role.timer" -p UnitFileState --value)" = disabled
  state=$(systemctl show "$u-$role.service" -p ActiveState --value)
  test "$state" = inactive || test "$state" = failed
done
systemctl is-active --quiet "$u-monitor.timer"
sudo test ! -e "$cfg/approval"; sudo test ! -L "$cfg/approval"
completed=1
echo 'PHASE B COMPLETE - GREEN MONITOR - TRADING AUTHORITY WITHHELD'
