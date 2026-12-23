#!/usr/bin/env bash
# Read-only candidate proof. NEVER deploy, append events, clear incidents,
# access credentials or change timers. Only our temporary checkout is removed.
set -euo pipefail
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply exact reviewed commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py | tar -xf - -C "$stage" --no-same-owner --no-same-permissions
cd "$stage"
/opt/crypto-yall/daily_execution_sender_sdk/bin/python -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
names=["aggressive_sol_triggered_exit_review","aggressive_sol_execution_review","daily_sol_lifecycle_review","supervised_trial_exit_review"]
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==54
'
/usr/bin/python3 -I -B -c '
import sys,time,json
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_lifecycle_review as l
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_close_evidence_review as c
from dataclasses import asdict
for _ in range(20):
    try:
        with l.ReviewJournal(m.JOURNAL) as j:
            assert j.state=="WATCHING"
            p,e=c.collect_terminal(j.attempt,j.response)
            assert l.ReviewJournal._verify_crosschecked(j.attempt,j.response,e,int(time.time()*1000))==p
            assert p.result=="STOP_LOSS_FILL_VERIFIED"
            print(json.dumps(asdict(p),sort_keys=True))
            print("LIVE STOP-LOSS PROOF VERIFIED - NO STATE CHANGED - MONITOR HOLD PRESERVED")
        break
    except BlockingIOError:time.sleep(1)
else:raise SystemExit("HOLD: journal busy; no change")
'
