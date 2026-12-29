"""Root-local Phase B operator authorization and recovery receipt binding.
No code installation, sending approval, API-agent key access or fault deletion.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import pwd
import re
import sqlite3
import stat
import sys
import time

PHASE_A='3c190195386e90ec835169bd3db9badef6f21b57'
BASE=Path('/opt/crypto-yall')
STAGE=BASE/'aggressive_execution_sender_release'
SCOPE='AGGRESSIVE_FIRST_STOP_PHASE_B_MONITOR_ONLY'
REASON='MISSING_PROTECTION_OR_FOREIGN_EXPOSURE'


def require(value,message='Phase B precondition failed'):
    if not value:raise RuntimeError('HOLD: '+message)


def bind_assignments(a,ma,recovery_digest):
    from testnet_paper_review.deployment import aggressive_stop_install_phase_a as p
    require('recovery_sha256' not in ma and re.fullmatch(r'[0-9a-f]{64}',recovery_digest),'invalid recovery digest')
    mraw=p.canonical(dict(ma,recovery_sha256=recovery_digest))
    return p.canonical(dict(a,monitor_assignment_sha256=p.digest(mraw))),mraw


def validate_record(record,auth):
    from testnet_paper_review import aggressive_sol_recovery_review as r
    require(type(record) is dict and set(record)=={'kind','fault','terminal_head','observed_at_s','recovered_at_s'}
            and record['kind']==r.KIND and record['fault']==auth['fault']
            and record['terminal_head']==auth['terminal_head'] and record['observed_at_s']==auth['observed_at_s']
            and type(record['recovered_at_s']) is int
            and auth['authorized_at_s']<=record['recovered_at_s']<=auth['authorized_at_s']+45
            and record['observed_at_s']<=record['recovered_at_s']<=record['observed_at_s']+45,
            'recovery audit does not match exact operator authorization')


def read_terminal(path,uid):
    require(sorted(p.name for p in path.iterdir())==[f'{i:08d}.json' for i in range(1,5)],'wrong journal history')
    f=path/'00000004.json';s=f.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==uid and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 0<s.st_size<=65536,'unsafe terminal record')
    fd=os.open(f,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        a=os.fstat(stream.fileno());raw=stream.read(65537);b=os.fstat(stream.fileno())
    require((s.st_dev,s.st_ino,s.st_size,s.st_ctime_ns,s.st_mtime_ns)==(a.st_dev,a.st_ino,a.st_size,a.st_ctime_ns,a.st_mtime_ns)==(b.st_dev,b.st_ino,b.st_size,b.st_ctime_ns,b.st_mtime_ns) and len(raw)==s.st_size,'terminal evidence changed')
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    e=json.loads(raw);require(set(e)=={'index','previous','kind','payload','sha256'} and e['index']==4 and e['kind']=='PROTECTIVE_TERMINAL_CROSSCHECK_REVIEW' and e['sha256']==trial._digest({k:v for k,v in e.items() if k!='sha256'}),'terminal record integrity failed')
    proof=e['payload']['proof']
    require(proof['result']=='STOP_LOSS_FILL_VERIFIED' and proof['positions']==proof['open_orders']==0 and proof['may_trade'] is proof['may_close'] is False,'not a verified protective stop')
    return e


def monitor_snapshot(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2,isolation_level=None)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        require(db.execute('PRAGMA quick_check').fetchall()==[('ok',)],'monitor database invalid')
        faults=db.execute('SELECT seq,when_s,reason FROM faults ORDER BY seq').fetchall()
        rows=db.execute('SELECT pending,incident,outcome,last_good,head,journal_state,transition_since,observed FROM current WHERE id=1').fetchall()
        require(len(faults)==len(rows)==1 and faults[0][0]==1 and faults[0][2]==REASON,'different or additional monitor fault')
        table=db.execute("SELECT type FROM sqlite_master WHERE name='operator_recovery'").fetchall()
        if table:
            require(table==[('table',)],'invalid recovery table')
            audit=db.execute('SELECT id,body FROM operator_recovery').fetchall()
            require(len(audit)==1 and audit[0][0]==1 and type(audit[0][1]) is str and len(audit[0][1])<=4096,'invalid recovery audit')
            record=json.loads(audit[0][1])
        else:record=None
        db.execute('COMMIT')
    return list(faults[0]),rows[0],record


def main():
    require(os.getuid()==0 and len(sys.argv)==3,'root staged operator invocation required')
    mode,st=sys.argv[1:];st=Path(st)
    require(mode in ('preflight','authorize','bind') and st.parent==BASE and re.fullmatch(r'\.aggressive-repair-b\.[A-Za-z0-9]+',st.name),'wrong staged recovery')
    for path in (BASE,*BASE.parents,STAGE,st,st/'testnet_paper_review',st/'testnet_paper_review'/'deployment'):
        s=path.lstat();require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,'unsafe source directory')
    require(Path(__file__).resolve()==st/'testnet_paper_review'/'deployment'/'aggressive_stop_bind_phase_b.py','wrong executing source')
    sys.path.insert(0,str(STAGE))
    from testnet_paper_review.deployment import aggressive_stop_install_phase_a as p
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as mb
    from testnet_paper_review import aggressive_sol_monitor_service_review as mon
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    for path in (p.SC,p.MC,p.BACKUP,p.CODE_BACKUP,p.CODE_BACKUP/'sender',p.CODE_BACKUP/'monitor'):
        p.root_dir(path,private=path in (p.SC,p.MC,p.BACKUP,p.CODE_BACKUP))
    bak=p.BACKUP/'phase-b-before-recovery-binding';authfile=st/'phase-b-authorization.json'
    require(not p.present(bak) and not p.present(p.SC/'approval') and not p.present(Path('/etc/crypto-yall/daily-execution-sender/approval')) and not p.present(Path('/etc/crypto-yall/daily-execution-sender/agent.key')),'authority or prior binding present')
    require({q.name for q in p.BACKUP.iterdir()}=={'approval','release.json','assignment.json'},'Phase A archive differs')
    p.private_file(p.SC/'agent.key',0o400) # Metadata only; do not read key.
    b.validate_exclusive_fence();p.unit_files(STAGE);p.stopped(('model','sender'))
    if mode=='preflight':require(p.prop(p.UNIT+'monitor.timer','ActiveState')=='active','monitor timer not active')
    else:p.stopped(('monitor',))
    sr=p.read_private(p.SC/'release.json');mr=p.read_private(p.MC/'assignment.json');hr=p.read_private(p.MC/'handoff.json')
    oldsr=p.read_private(p.BACKUP/'release.json');oldmr=p.read_private(p.BACKUP/'assignment.json');oldapproval=p.read_private(p.BACKUP/'approval',0o400)
    b.validate_approval(oldsr,oldapproval)
    admin=pwd.getpwnam('testadmin');model=pwd.getpwnam(b.MODEL_USER)
    def ident(path,directory=True,uid=admin.pw_uid,mode=None):return b.identity(path,uid=uid,mode=mode if mode is not None else (0o700 if directory else 0o600),directory=directory)
    sig=ident(b.SIGNAL,uid=model.pw_uid,mode=0o750)
    sd=b.measure(STAGE);md=mb.measure(p.MONITOR)
    a=b.parse_release(sr,manifest=sd,model_uid=model.pw_uid,signal_identity=sig)
    oa=b.parse_release(oldsr,manifest=b.measure(p.CODE_BACKUP/'sender'),model_uid=model.pw_uid,signal_identity=sig)
    ma,oma,h=json.loads(mr),json.loads(oldmr),json.loads(hr)
    ids={'journal_identity':ident(mon.JOURNAL),'monitor_identity':ident(mon.MONITOR),'database_identity':ident(mon.MONITOR/'monitor.sqlite3',False)}
    url=p.read_private(p.MC/'check.url').decode('ascii').strip()
    mb.validate_assignment(ma,url,manifest=md,identities=ids)
    mb.validate_assignment(oma,url,manifest=mb.measure(p.CODE_BACKUP/'monitor'),identities=ids)
    mon._destination(url,(ma['legacy_sha256'],ma['v2_sha256'],ma['daily_sha256']))
    require(oa['monitor_assignment_sha256']==p.digest(oldmr) and a['monitor_assignment_sha256']==p.digest(mr)
        and 'recovery_sha256' not in ma and a['commit']==ma['release_commit']==PHASE_A
        and a['journal_identity']==ids['journal_identity'] and a['transport_identity']==ident(t.ROOT)
        and a['transport_db_identity']==ident(t.ROOT/'transport.sqlite3',False)
        and a['handoff_sha256']==ma['handoff_sha256']==p.digest(hr)
        and h['result']=='DAILY_HANDOFF_FLAT_VERIFIED' and h['nonce_floor']==a['nonce_floor'], 'Phase A identity or authority changed')
    require((sr,mr)==p.new_assignments(oa,oma,commit=PHASE_A,sender_digest=sd,monitor_digest=md),'not the exact unarmed Phase A assignment')
    terminal=read_terminal(mon.JOURNAL,admin.pw_uid);head=terminal['sha256']
    fault,row,record=monitor_snapshot(mon.MONITOR/'monitor.sqlite3')
    pending,incident,outcome,good,stored_head,state,since,observed=row
    require(stored_head==head and state=='IDLE' and outcome=='FLAT_VERIFIED' and since is None and type(observed) is int,'monitor has not observed reconciled flat journal')
    if mode=='preflight':
        require(record is None and incident==REASON,'not the original held incident')
        print('PHASE A INSTALLED SOURCE, ORIGINAL APPROVAL ARCHIVE, EXACT FLAT JOURNAL AND MONITOR FAULT VERIFIED');return
    require(pending==0,'monitor delivery incomplete')
    if mode=='authorize':
        now=int(time.time());require(record is None and incident==REASON and 0<=now-observed<=45 and (good is None or good<observed),'fresh delivered latched flat receipt required')
        auth={'scope':SCOPE,'phase_a_commit':PHASE_A,'sender_sha256':p.digest(sr),'monitor_sha256':p.digest(mr),
              'terminal_head':head,'fault':fault,'observed_at_s':observed,'authorized_at_s':now}
        p.write_new(authfile,p.canonical(auth));print('EXACT STOP INCIDENT AUTHORIZATION RECORDED - NO SENDING APPROVAL');return
    auth=json.loads(p.read_private(authfile))
    require(auth['scope']==SCOPE and auth['phase_a_commit']==PHASE_A and auth['sender_sha256']==p.digest(sr) and auth['monitor_sha256']==p.digest(mr)
            and auth['fault']==fault and auth['terminal_head']==head and auth['observed_at_s']==observed and incident is None and good is None and record is not None,'no exact pending recovery audit')
    validate_record(record,auth);rd=trial._digest(record)
    ns,nm=bind_assignments(a,ma,rd)
    b.parse_release(ns,manifest=sd,model_uid=model.pw_uid,signal_identity=sig)
    mb.validate_assignment(json.loads(nm),url,manifest=md,identities=ids)
    bak.mkdir(mode=0o700)
    p.write_new(bak/'monitor-recovery-authorized.json',p.canonical(auth));p.write_new(bak/'monitor-recovery-record.json',p.canonical(record))
    os.rename(p.SC/'release.json',bak/'phase-a-release.json');os.rename(p.MC/'assignment.json',bak/'phase-a-assignment.json')
    p.fsync_dir(bak);p.fsync_dir(p.SC);p.fsync_dir(p.MC)
    p.write_new(p.MC/'assignment.json',nm);p.write_new(p.SC/'release.json',ns)
    require(not p.present(p.SC/'approval'),'sending approval unexpectedly present')
    print('RECOVERY AUDIT BOUND TO ROOT ASSIGNMENT - ORIGINAL FAULT AND APPROVAL ARCHIVED - NO SENDING AUTHORITY')

if __name__=='__main__':
    try:main()
    except Exception as exc:
        if isinstance(exc,RuntimeError) and str(exc).startswith('HOLD: '):print(str(exc),file=sys.stderr)
        else:print('HOLD: Phase B validation failed ('+type(exc).__name__+')',file=sys.stderr)
        raise SystemExit(2)
