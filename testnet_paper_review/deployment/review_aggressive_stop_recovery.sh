#!/usr/bin/env bash
# Isolated shadow recovery only. NEVER change VPS services, credentials or
# persistent state, send orders, or deliver an alert. Testnet public reads only.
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
sdk=/opt/crypto-yall/daily_execution_sender_sdk/bin/python
"$sdk" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
names="aggressive_sol_recovery_review aggressive_sol_triggered_exit_review aggressive_sol_execution_review daily_sol_lifecycle_review supervised_trial_exit_review aggressive_sol_monitor_release aggressive_sol_sender_bootstrap".split()
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review.test_"+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==73
'
"$sdk" -I -B - <<'PY'
import sys,time,sqlite3,os,shutil,tempfile
from contextlib import closing
from pathlib import Path
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_lifecycle_review as l
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_signed_transport_review as t
from testnet_paper_review import aggressive_sol_recovery_review as r
from testnet_paper_review import supervised_sol_testnet_trial as trial

def backup(src,dst):
    fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    a=sqlite3.connect(src.as_uri()+"?mode=ro",uri=True,timeout=2)
    try:
        a.execute("PRAGMA query_only=ON")
        b=sqlite3.connect(dst)
        try:a.backup(b,pages=-1)
        finally:b.close()
    finally:a.close()

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);jp=root/l.STATE_NAME;mp=root/m.MONITOR.name;tp=root/t.STATE_NAME
    for p in (jp,mp,tp):p.mkdir(mode=0o700)
    for _ in range(25):
        try:
            with l.ReviewJournal(m.JOURNAL) as original:
                assert original.state=="WATCHING" and len(original._events)==3
                for e in original._events:
                    name=f"{e['index']:08d}.json"
                    shutil.copyfile(m.JOURNAL/name,jp/name);(jp/name).chmod(0o600)
            break
        except BlockingIOError:time.sleep(1)
    else:raise SystemExit("HOLD: journal busy")
    backup(t.ROOT/"transport.sqlite3",tp/"transport.sqlite3")
    # The monitor may be between begin/finish/delivered. Wait for one
    # completed real incident snapshot without ever locking/writing its DB.
    for _ in range(25):
        backup(m.MONITOR/"monitor.sqlite3",mp/"monitor.sqlite3")
        with closing(sqlite3.connect((mp/"monitor.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            pending,incident=db.execute("SELECT pending,incident FROM current WHERE id=1").fetchone()
        assert incident==r.REASON
        if pending==0:break
        (mp/"monitor.sqlite3").unlink();time.sleep(1)
    else:raise SystemExit("HOLD: monitor snapshot not delivered")
    with t.TransportLedger(tp) as transport,l.ReviewJournal(jp) as j,m.MonitorLedger(mp) as ledger:
        before=r._faults(ledger.db);assert len(before)==1
        proof=j.reconcile_terminal_live_review()
        assert proof.result=="STOP_LOSS_FILL_VERIFIED" and proof.positions==proof.open_orders==0 and j.state=="IDLE"
        assert m._flat_twice() is True
        now=int(time.time());ledger.begin(now)
        obs=m.Observation("FLAT_VERIFIED",m._head(j),"IDLE")
        red=ledger.finish(obs,now)
        # Simulated deliveries in disposable COPY only; no external pings.
        ledger.delivered(red,"FAILURE_REPORTED",now)
        now=int(time.time());candidate=r.candidate(j,ledger,transport,now=now)
        digest=r.acknowledge(j,ledger,transport,now=now,approved_digest=trial._digest(candidate))
        assert r._faults(ledger.db)==before and ledger.view()[1] is None
        assignment={"scope":"AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1","monitor_only":True,
            "journal_identity":m._identity(jp,directory=True),"monitor_identity":m._identity(mp,directory=True),
            "database_identity":m._identity(mp/"monitor.sqlite3",directory=False),"recovery_sha256":digest}
        try:t.read_monitor_gate(j,now=now,assignment=assignment,path=mp)
        except t.TransportHold:pass
        else:raise AssertionError("admitted without new delivery")
        now=int(time.time());ledger.begin(now);green=ledger.finish(obs,now)
        ledger.delivered(green,"SUCCESS_REPORTED",now)
        assert t.read_monitor_gate(j,now=now,assignment=assignment,path=mp).outcome=="FLAT_VERIFIED"
        assert r._faults(ledger.db)==before
        print("SHADOW STOP RECOVERY VERIFIED: original public proof, exact acknowledged transport, original fault preserved, new delivery required",flush=True)
        print("SIMULATED HEARTBEATS ONLY - VPS STATE UNCHANGED - TRADING HOLD PRESERVED",flush=True)
PY
