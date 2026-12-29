"""Keyless, explicitly authorized first-stop acknowledgement and read-only gate.
The original journal and transport are mounted read-only. Only the monitor DB
is writable in the acknowledgement transient service. No signer, no sends.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import pwd
import sqlite3
import sys
import tempfile
import time

STAGE=Path('/opt/crypto-yall/aggressive_execution_sender_release')
PHASE_A='3c190195386e90ec835169bd3db9badef6f21b57'
SCOPE='AGGRESSIVE_FIRST_STOP_PHASE_B_MONITOR_ONLY'
ACK_UNIT='testnet-aggressive-stop-ack.service'
GATE_UNIT='testnet-aggressive-stop-recovery-gate.service'


def authorized(record,auth,*,now,sender_sha,monitor_sha):
    from testnet_paper_review import aggressive_sol_recovery_review as r
    r._require(type(auth) is dict and set(auth)=={'scope','phase_a_commit','sender_sha256','monitor_sha256','terminal_head','fault','observed_at_s','authorized_at_s'}
        and auth['scope']==SCOPE and auth['phase_a_commit']==PHASE_A
        and auth['sender_sha256']==sender_sha and auth['monitor_sha256']==monitor_sha
        and type(auth['authorized_at_s']) is int and 0<=now-auth['authorized_at_s']<=45
        and record['recovered_at_s']==now and record['terminal_head']==auth['terminal_head']
        and record['fault']==auth['fault'] and record['observed_at_s']==auth['observed_at_s'])


def acknowledge_exact(j,ledger,transport,auth,*,now,sender_sha,monitor_sha,wire_factory):
    from testnet_paper_review import aggressive_sol_recovery_review as r
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    record=r.candidate(j,ledger,transport,now=now,wire_factory=wire_factory)
    authorized(record,auth,now=now,sender_sha=sender_sha,monitor_sha=monitor_sha)
    faults=r._faults(ledger.db);digest=r.acknowledge(j,ledger,transport,now=now,approved_digest=trial._digest(record),wire_factory=wire_factory)
    r._require(r._faults(ledger.db)==faults and ledger.view()[1] is None and ledger.view()[3] is None)
    return digest


def backup_transport(src,dst):
    fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    with closing(sqlite3.connect(src.as_uri()+'?mode=ro',uri=True,timeout=2)) as origin,closing(sqlite3.connect(dst)) as dest:
        origin.execute('PRAGMA query_only=ON')
        if origin.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('transport integrity')
        origin.backup(dest,pages=-1)


def main():
    if os.getuid()==0 or os.getuid()!=pwd.getpwnam('testadmin').pw_uid or len(sys.argv)!=2 or sys.argv[1] not in ('ack','gate'):raise ValueError('invalid invocation')
    mode=sys.argv[1];unit=ACK_UNIT if mode=='ack' else GATE_UNIT
    sys.path.insert(0,str(STAGE))
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review import aggressive_sol_lifecycle_review as l
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import aggressive_sol_recovery_review as r
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    from importlib.metadata import version
    raw=b._credential(unit,'release.json');mr=b._credential(unit,'monitor-assignment.json')
    model_uid=pwd.getpwnam(b.MODEL_USER).pw_uid
    a=b.parse_release(raw,manifest=b.measure(),model_uid=model_uid,signal_identity=b.identity(b.SIGNAL,uid=model_uid,mode=0o750,directory=True))
    b.validate_exclusive_fence();ma=json.loads(mr)
    sender_sha=hashlib.sha256(raw).hexdigest();monitor_sha=hashlib.sha256(mr).hexdigest()
    assert a['commit']==ma['release_commit']==PHASE_A and monitor_sha==a['monitor_assignment_sha256']
    assert ma['monitor_only'] is True and ma['scope']=='AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1' and ma['handoff_sha256']==a['handoff_sha256']
    assert ma['journal_identity']==a['journal_identity']==m._identity(m.JOURNAL,directory=True)
    assert ma['monitor_identity']==m._identity(m.MONITOR,directory=True) and ma['database_identity']==m._identity(m.MONITOR/'monitor.sqlite3',directory=False)
    assert a['transport_identity']==m._identity(t.ROOT,directory=True) and a['transport_db_identity']==m._identity(t.ROOT/'transport.sqlite3',directory=False)
    assert version('hyperliquid-python-sdk')==trial.SDK_VERSION_REVIEWED
    if mode=='gate':
        assert 'recovery_sha256' in ma
        for _ in range(25):
            try:
                with l.ReviewJournal(m.JOURNAL) as j:
                    assert j.state=='IDLE' and len(j._events)==4
                    receipt=t.read_monitor_gate(j,now=int(time.time()),assignment=ma)
                    assert receipt.outcome=='FLAT_VERIFIED' and receipt.incident is None
                    print('REAL GREEN MONITOR DELIVERY AND EXACT HISTORICAL RECOVERY VERIFIED - MONITOR ONLY',flush=True);return
            except (BlockingIOError,t.TransportHold):time.sleep(1)
        raise ValueError('fresh green receipt unavailable')
    assert 'recovery_sha256' not in ma
    auth=json.loads(b._credential(unit,'phase-b-authorization.json'))
    # Copy only the transport DB using a read-only SQLite snapshot. The
    # original is bound read-only and no entries/nonce/ACKs are changed.
    with tempfile.TemporaryDirectory() as tmp:
        tp=Path(tmp)/t.STATE_NAME;tp.mkdir(mode=0o700)
        backup_transport(t.ROOT/'transport.sqlite3',tp/'transport.sqlite3')
        with t.TransportLedger(tp,nonce_floor=a['nonce_floor']) as transport,l.ReviewJournal(m.JOURNAL) as j,m.MonitorLedger(m.MONITOR) as ledger:
            # Current account flatness again, not merely yesterday's proof.
            assert m._flat_twice() is True
            now=int(time.time());acknowledge_exact(j,ledger,transport,auth,now=now,sender_sha=sender_sha,monitor_sha=monitor_sha,wire_factory=trial._wire)
            print('EXACT VERIFIED STOP INCIDENT ACKNOWLEDGED - FAULT HISTORY PRESERVED - FRESH REAL HEARTBEAT REQUIRED',flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('HOLD: Phase B monitor recovery failed ('+type(exc).__name__+')',file=sys.stderr)
        raise SystemExit(2)
