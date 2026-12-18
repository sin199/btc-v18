"""Registration receipts for an open research lab; immutable local snapshots, not signed timestamps."""
import shutil,sys
from pathlib import Path
from core import *
HERE=Path(__file__).resolve().parent
POLICY_FILES=('core.py','data.py','registry.py','runner.py','evaluate.py','leaderboard.py','baseline.py','collect.py','neutral_cuts.json','risk.py')
def policy():return {n:sha(HERE/n) for n in POLICY_FILES}
def validate_spec(s):
    identifier(s['experiment_id']);identifier(s['participant']);identifier(s['model_id'])
    need(s['mode'] in ('historical','prospective'),'mode')
    need(type(s['start']) is int and type(s['end']) is int and s['start']%DAY==s['end']%DAY==0 and s['start']<s['end'],'UTC day bounds')
    need(isinstance(s['venues'],list) and bool(s['venues']) and len(set(s['venues']))==len(s['venues']) and set(s['venues'])<=set(VENUES),'venues')
    need(type(s['lookback']) is int and 1<=s['lookback']<=12000,'lookback')
    need(type(s['cooldown']) is int and 0<=s['cooldown']<=288,'cooldown')
    need(isinstance(s['command'],list) and len(s['command'])>=2 and all(isinstance(x,str) and x for x in s['command']),'command')
    need(s['command'][0] in ('python','node'),'supported launcher')
    need(isinstance(s.get('hypothesis'),str) and s['hypothesis'].strip(),'hypothesis')
    need(type(s.get('training_last_label_ms')) is int or s.get('training_last_label_ms') is None,'training provenance')
    need(isinstance(s.get('training_sources'),list),'training sources')
    need(s.get('valid_until') is None or type(s['valid_until']) is int and s['end']<=s['valid_until'],'model expiry')
    if s['mode']=='prospective':
        need(s['start']>=ARCHIVE_END and type(s['training_last_label_ms']) is int and s['training_last_label_ms']<s['start'],'training label cutoff')
        need(bool(s['training_sources']),'training provenance required')
    else:need(isinstance(s.get('dataset_id'),str) and re.fullmatch('[0-9a-f]{64}',s['dataset_id']),'historical dataset identity')
    return s
def register(lab,spec,package,clock=now):
    s=validate_spec(spec);at=clock()
    if s['mode']=='prospective':need(at<s['start'],'prospective registration must precede cohort')
    root=Path(lab)/'experiments'/s['experiment_id'];package=Path(package).resolve()
    need(package.is_dir() and not root.exists(),'duplicate experiment/package missing')
    files=file_map(package)
    if s['mode']=='prospective' and (package/'provenance.json').exists():
        kind=read(package/'provenance.json').get('kind')
        need(kind!='historical-replay-only','archived predictions forbidden in prospective run')
        need(kind!='conditional-v17-risk','V15 training cutoff unverified; no formal prospective registration')
    entry=Path(s['command'][1])
    need(not entry.is_absolute() and '..' not in entry.parts and entry.as_posix() in files,'entry must be in package')
    root.mkdir(parents=True)
    shutil.copytree(package,root/'model',ignore=shutil.ignore_patterns('__pycache__'))
    verify_files(root/'model',files)
    receipt=dict(schema=SCHEMA,spec=s,registered_ms=at,model_files=files,policy=policy(),status='registered_local')
    receipt['registration_id']=digest(canonical(receipt));put(root/'registration.json',receipt)
    return root
def open_registration(root):
    root=Path(root);r=read(root/'registration.json');body={k:v for k,v in r.items() if k!='registration_id'}
    need(digest(canonical(body))==r['registration_id'],'registration identity')
    validate_spec(r['spec']);verify_files(root/'model',r['model_files'])
    need(r['policy']==policy(),'evaluator/runner version changed; new experiment required')
    if r['spec']['mode']=='prospective':need(r['registered_ms']<r['spec']['start'],'late registration')
    return r
def failure(root,stage,reason):
    root=Path(root);r=open_registration(root)
    p=root/'failures'/f'{now()}-{os.urandom(4).hex()}.json'
    put(p,dict(registration_id=r['registration_id'],stage=stage,reason=str(reason)[:4000],recorded_ms=now()))
    return p
