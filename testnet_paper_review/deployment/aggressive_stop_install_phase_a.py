"""Root-local Phase A release maintenance. Retires authority; cannot arm sender.
No API key contents, order operations, monitor or journal state mutation.
Only the explicit shell installer may invoke these root-owned staged sources.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys

BASE=Path('/opt/crypto-yall')
SENDER=BASE/'aggressive_execution_sender_release'
MONITOR=BASE/'aggressive_execution_monitor_release'
SC=Path('/etc/crypto-yall/aggressive-execution-sender')
MC=Path('/etc/crypto-yall/aggressive-execution-monitor')
BACKUP=SC/'stop-recovery-20261224'
CODE_BACKUP=BASE/'aggressive_stop_recovery_backup_20261224'
UNIT='testnet-aggressive-execution-'


def require(value, message='release precondition failed'):
    if not value:raise RuntimeError('HOLD: '+message)


def digest(raw):return hashlib.sha256(raw).hexdigest()


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')


def present(p):return os.path.lexists(p)


def root_dir(p,private=False):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and
            (not private or stat.S_IMODE(s.st_mode)==0o700),'unsafe root directory')


def private_file(p,mode=None):
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o077
            and (mode is None or stat.S_IMODE(s.st_mode)==mode),'unsafe existing credential metadata')
    return s


def read_private(p,mode=None):
    s=private_file(p,mode)
    require(0<s.st_size<=4096,'invalid assignment length')
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        a=os.fstat(f.fileno());raw=f.read(4097);b=os.fstat(f.fileno())
    require((a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns,a.st_ctime_ns)==
            (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)==
            (b.st_dev,b.st_ino,b.st_size,b.st_mtime_ns,b.st_ctime_ns) and len(raw)==s.st_size,
            'assignment changed')
    return raw


def fsync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def write_new(path,raw):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    fsync_dir(path.parent)


def new_assignments(a,ma,*,commit,sender_digest,monitor_digest):
    require(re.fullmatch(r'[0-9a-f]{40}',commit) and all(re.fullmatch(r'[0-9a-f]{64}',v) for v in (sender_digest,monitor_digest)),
            'invalid new release digest')
    require('recovery_sha256' not in ma,'unexpected prior recovery')
    m=dict(ma,manifest_sha256=monitor_digest,release_commit=commit)
    mraw=canonical(m)
    s=dict(a,manifest=sender_digest,commit=commit,monitor_assignment_sha256=digest(mraw))
    return canonical(s),mraw


def prop(unit,key):
    return subprocess.check_output(['systemctl','show',unit,'-p',key,'--value'],text=True).strip()


def unit_files(candidate):
    for role in ('model','sender','monitor'):
        for suffix in ('timer','service'):
            name=UNIT+role+'.'+suffix
            p=Path('/etc/systemd/system')/name
            s=p.lstat()
            require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022
                    and p.read_bytes()==(candidate/'testnet_paper_review'/'deployment'/name).read_bytes()
                    and prop(name,'FragmentPath')==str(p) and prop(name,'DropInPaths')=='','unexpected unit definition: '+name)
            if suffix=='service':require(prop(name,'LoadState')=='loaded','service unavailable')
    for role in ('model','sender','monitor'):
        for suffix in ('timer','service'):
            require(prop('testnet-daily-execution-'+role+'.'+suffix,'ActiveState')=='inactive','Daily not inactive')
    for name in ('testnet-one-shot-sender.service','testnet-one-shot-sender.timer','testnet-collector-offline-review.service'):
        require(prop(name,'ActiveState') in ('inactive','failed'),'other sender/collector active')


def stopped(roles):
    for role in roles:
        require(prop(UNIT+role+'.timer','ActiveState')=='inactive' and
                prop(UNIT+role+'.timer','UnitFileState')=='disabled' and
                prop(UNIT+role+'.service','ActiveState') in ('inactive','failed') and
                prop(UNIT+role+'.service','Job') in ('','0'),'unit not quiescent: '+role)


def main():
    require(os.getuid()==0 and len(sys.argv)==5,'root staged operator invocation required')
    mode,st,mt,commit=sys.argv[1:];st=Path(st);mt=Path(mt)
    require(re.fullmatch(r'[0-9a-f]{40}',commit) and st.parent==mt.parent==BASE
            and re.fullmatch(r'\.aggressive-repair-sender\.[A-Za-z0-9]+',st.name)
            and re.fullmatch(r'\.aggressive-repair-monitor\.[A-Za-z0-9]+',mt.name),'wrong staged release')
    for p in (BASE,*BASE.parents,Path('/etc/crypto-yall'),SC,MC,st,mt,SENDER,MONITOR):root_dir(p,private=p in (SC,MC))
    require(Path(__file__).resolve()==st/'testnet_paper_review'/'deployment'/'aggressive_stop_install_phase_a.py','wrong executing source')
    sys.path.insert(0,str(st))
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as mb
    from testnet_paper_review import aggressive_sol_monitor_service_review as mon
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    b.validate_exclusive_fence();unit_files(st)
    require(not present(CODE_BACKUP),'previous code backup exists')
    if mode=='install':
        root_dir(BACKUP,private=True)
        require(not present(SC/'approval') and {p.name for p in BACKUP.iterdir()}=={'approval'},'approval not safely retired')
        approval=read_private(BACKUP/'approval',0o400)
    else:
        require(mode in ('preflight','retire') and not present(BACKUP),'previous phase A record exists')
        approval=read_private(SC/'approval',0o400)
    sr=read_private(SC/'release.json');mr=read_private(MC/'assignment.json');hr=read_private(MC/'handoff.json')
    # Never read or copy the signing key; metadata only.
    key=private_file(SC/'agent.key',0o400);require(64<=key.st_size<=66,'existing Testnet agent metadata invalid')
    require(not present(Path('/etc/crypto-yall/daily-execution-sender/approval')) and
            not present(Path('/etc/crypto-yall/daily-execution-sender/agent.key')),'Daily authority still present')
    model=pwd.getpwnam(b.MODEL_USER);admin=pwd.getpwnam('testadmin')
    def ident(p,directory=True,uid=admin.pw_uid,mode=None):
        return b.identity(p,uid=uid,mode=mode if mode is not None else (0o700 if directory else 0o600),directory=directory)
    signal=ident(b.SIGNAL,uid=model.pw_uid,mode=0o750)
    a=b.parse_release(sr,manifest=b.measure(SENDER),model_uid=model.pw_uid,signal_identity=signal)
    b.validate_approval(sr,approval);b.signal_dir(a)
    ma=json.loads(mr);h=json.loads(hr)
    ids={'journal_identity':ident(mon.JOURNAL),'monitor_identity':ident(mon.MONITOR),
         'database_identity':ident(mon.MONITOR/'monitor.sqlite3',False)}
    # The existing alert secret is only read locally for the original assignment check.
    url=read_private(MC/'check.url').decode('ascii').strip()
    mb.validate_assignment(ma,url,manifest=mb.measure(MONITOR),identities=ids)
    mon._destination(url,(ma['legacy_sha256'],ma['v2_sha256'],ma['daily_sha256']))
    require('recovery_sha256' not in ma and a['monitor_assignment_sha256']==digest(mr)
            and a['handoff_sha256']==ma['handoff_sha256']==digest(hr)
            and a['journal_identity']==ids['journal_identity'] and a['transport_identity']==ident(t.ROOT)
            and a['transport_db_identity']==ident(t.ROOT/'transport.sqlite3',False)
            and h['result']=='DAILY_HANDOFF_FLAT_VERIFIED' and h['nonce_floor']==a['nonce_floor'],
            'prior release identity or handoff differs')
    # Preserve the original strategy files byte-for-byte; never alter model parameters.
    for name in b.NAMES-{'testnet_paper_review'}:
        require((st/name).read_bytes()==(SENDER/name).read_bytes(),'original model source changed')
    sraw,mraw=new_assignments(a,ma,commit=commit,sender_digest=b.measure(st),monitor_digest=mb.measure(mt))
    b.parse_release(sraw,manifest=b.measure(st),model_uid=model.pw_uid,signal_identity=signal)
    mb.validate_assignment(json.loads(mraw),url,manifest=mb.measure(mt),identities=ids)
    if mode=='preflight':
        print('EXISTING RELEASE, STATE IDENTITIES, UNITS, HANDOFF AND NEW SOURCE VERIFIED');return
    stopped(('model','sender'))
    if mode=='retire':
        BACKUP.mkdir(mode=0o700)
        os.rename(SC/'approval',BACKUP/'approval');fsync_dir(BACKUP);fsync_dir(SC)
        print('ORIGINAL APPROVAL ARCHIVED - SENDING AUTHORITY WITHHELD');return
    stopped(('monitor',))
    # Permanent changes, no automatic rollback: old data/credentials retained.
    # If interrupted, the approval stays absent and sending remains fenced.
    CODE_BACKUP.mkdir(mode=0o700)
    os.rename(SENDER,CODE_BACKUP/'sender');os.rename(MONITOR,CODE_BACKUP/'monitor')
    os.rename(st,SENDER);os.rename(mt,MONITOR);fsync_dir(BASE);fsync_dir(CODE_BACKUP)
    os.rename(SC/'release.json',BACKUP/'release.json')
    os.rename(MC/'assignment.json',BACKUP/'assignment.json');fsync_dir(BACKUP);fsync_dir(MC);fsync_dir(SC)
    write_new(MC/'assignment.json',mraw);write_new(SC/'release.json',sraw)
    require(not present(SC/'approval'),'approval unexpectedly present')
    print('REPAIRED RELEASE INSTALLED - OLD SOURCES AND ASSIGNMENTS ARCHIVED - NO APPROVAL')

if __name__=='__main__':
    try:main()
    except Exception as exc:
        # Do not log credential contents or exception values.
        if isinstance(exc,RuntimeError) and str(exc).startswith('HOLD: '):print(str(exc),file=sys.stderr)
        else:print('HOLD: phase A release validation failed ('+type(exc).__name__+')',file=sys.stderr)
        raise SystemExit(2)
