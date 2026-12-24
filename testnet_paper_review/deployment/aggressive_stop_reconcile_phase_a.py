"""Phase A keyless reconciliation: append one exact verified terminal event.
No exchange writes, signer, fault acknowledgement or monitor DB mutations.
"""
from contextlib import closing
import hashlib
import json
import os
import pwd
import sqlite3
import sys
import time
from types import SimpleNamespace
from pathlib import Path

STAGE=Path('/opt/crypto-yall/aggressive_execution_sender_release')
UNIT='testnet-aggressive-stop-reconcile.service'


def reconcile(j, transport, db, *, collect, clock, wire_factory):
    from testnet_paper_review import aggressive_sol_recovery_review as r
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_lifecycle_review as l
    r._require(j.state=='WATCHING' and len(j._events)==3 and
        [e['kind'] for e in j._events]==['INITIALIZED','ENTRY_REVIEW_CLAIMED','ENTRY_ACK_OBSERVED'])
    faults=r._faults(db);r._require(len(faults)==1 and not r._has_recovery(db))
    pending,incident,outcome,head,state=db.execute('SELECT pending,incident,outcome,head,journal_state FROM current WHERE id=1').fetchone()
    r._require(pending==0 and incident==outcome==r.REASON and head==m._head(j) and state=='WATCHING')
    r._transport_exact(transport,j._events[1],j._events[2],wire_factory=wire_factory)
    proof,evidence=collect(j.attempt,j.response)
    r._require(proof.result=='STOP_LOSS_FILL_VERIFIED' and proof.positions==proof.open_orders==0)
    r._require(l.ReviewJournal._verify_crosschecked(j.attempt,j.response,evidence,int(clock()*1000))==proof)
    seq,when,reason=faults[0]
    closed_s=max(f['time'] for f in evidence['fills'] if f['dir']=='Close Long')//1000
    r._require(seq==1 and reason==r.REASON and type(when) is int and 0<=when-closed_s<=120 and when<=int(clock()))
    result=j.reconcile_terminal_live_review(clock=clock,collect=lambda *a,**kw:(proof,evidence))
    r._require(result==proof and j.state=='IDLE' and len(j._events)==4 and r._faults(db)==faults)
    r._terminal(j,faults[0])
    return result


def main():
    if os.getuid()!=pwd.getpwnam('testadmin').pw_uid or os.getuid()==0:raise ValueError('wrong user')
    sys.path.insert(0,str(STAGE))
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review import aggressive_sol_lifecycle_review as l
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import aggressive_sol_close_evidence_review as c
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    from importlib.metadata import version
    raw=b._credential(UNIT,'release.json');mr=b._credential(UNIT,'monitor-assignment.json')
    model_uid=pwd.getpwnam(b.MODEL_USER).pw_uid
    a=b.parse_release(raw,manifest=b.measure(),model_uid=model_uid,signal_identity=b.identity(b.SIGNAL,uid=model_uid,mode=0o750,directory=True))
    b.validate_exclusive_fence();ma=json.loads(mr)
    assert hashlib.sha256(mr).hexdigest()==a['monitor_assignment_sha256'] and 'recovery_sha256' not in ma
    assert ma['monitor_only'] is True and ma['scope']=='AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1' and ma['handoff_sha256']==a['handoff_sha256']
    assert ma['journal_identity']==a['journal_identity']==m._identity(m.JOURNAL,directory=True)
    assert ma['monitor_identity']==m._identity(m.MONITOR,directory=True) and ma['database_identity']==m._identity(m.MONITOR/'monitor.sqlite3',directory=False)
    assert a['transport_identity']==m._identity(t.ROOT,directory=True) and a['transport_db_identity']==m._identity(t.ROOT/'transport.sqlite3',directory=False)
    assert version('hyperliquid-python-sdk')==trial.SDK_VERSION_REVIEWED
    def ro(p):
        db=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2,isolation_level=None)
        db.execute('PRAGMA query_only=ON')
        if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:db.close();raise ValueError('database invalid')
        return db
    with l.ReviewJournal(m.JOURNAL) as j,closing(ro(t.ROOT/'transport.sqlite3')) as td,closing(ro(m.MONITOR/'monitor.sqlite3')) as md:
        result=reconcile(j,SimpleNamespace(db=td,nonce_floor=a['nonce_floor']),md,collect=c.collect_terminal,clock=time.time,wire_factory=trial._wire)
        print('ACTUAL STOP-LOSS JOURNAL RECONCILED - IDLE - FAULT HISTORY PRESERVED - NO SENDING AUTHORITY',flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('HOLD: terminal reconciliation failed ('+type(exc).__name__+')',file=sys.stderr)
        raise SystemExit(2)
