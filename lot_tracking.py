"""Company Normal / Level II / AQL 0.4 quantity only. No lot acceptance judgment."""
import hashlib,json,re,datetime as dt
from pathlib import Path
from core import DataError,atomic_json,mac,RANGE_KEYS,validate_ranges
from engine import STAGE_NAMES

REFERENCE='CT OQC Normal / Level II / AQL 0.4 (2026-12-23)'
PLAN_KEYS=('lot_key','po','lot_id','lot_quantity','standard_sample','manual_sample','required_sample','sampling_mode','sampling_reference','FW',*RANGE_KEYS)
def integer(value,label):
 s=str(value)
 if not re.fullmatch(r'[0-9]{1,9}',s) or int(s)<1:raise DataError(label+' must be a positive integer (1–999999999).')
 return int(s)

def standard_quantity(n):
 n=integer(n,'Lot Quantity')
 if n<=32:return n
 if n<=500:return 32
 if n<=3200:return 125
 if n<=10000:return 200
 if n<=35000:return 315
 return None

def quantities(lot,override):
 n=integer(lot,'Lot Quantity');auto=standard_quantity(n)
 manual=None if override=='' or override is None else integer(override,'Sample Quantity')
 if manual is not None and manual>n:raise DataError('Sample Quantity cannot exceed Lot Quantity.')
 if auto is None and manual is None:raise DataError('Lot exceeds company table (35,000). Enter approved manual Sample Quantity.')
 return n,auto,manual,manual if manual is not None else auto

def key_for(po,lot_id):
 po=str(po).strip().upper();lot_id=str(lot_id).strip().upper()
 if not po or not lot_id or len(po)>120 or len(lot_id)>60 or any(ord(c)<32 for c in po+lot_id):
  raise DataError('Enter PO and Lot ID (max 120 / 60 characters).')
 return hashlib.sha256(json.dumps([po,lot_id],ensure_ascii=False).encode()).hexdigest()

def make_plan(meta,lot_id,lot,override):
 po=meta['po'].strip().upper();lot_id=lot_id.strip().upper()
 n,auto,manual,required=quantities(lot,override)
 return {'lot_key':key_for(po,lot_id),'po':po,'lot_id':lot_id,'lot_quantity':n,'standard_sample':auto,
  'manual_sample':manual,'required_sample':required,'sampling_mode':'MANUAL' if manual is not None else 'AUTO',
  'sampling_reference':REFERENCE,'FW':meta['FW'],**validate_ranges(meta)}

def read_json(path):
 return json.loads(Path(path).read_text(encoding='utf-8'))

def plan_path(root,key):
 if not re.fullmatch('[0-9a-f]{64}',key):raise DataError('Invalid lot key.')
 return Path(root)/'lots'/(key+'.json')

def validate_plan(plan):
 m={k:plan[k] for k in PLAN_KEYS}
 x=make_plan(m,m['lot_id'],m['lot_quantity'],m['manual_sample'])
 if m!=x:raise DataError('Invalid saved lot plan; contact QA.')
 return m

def find_plan(root,po,lot_id):
 p=plan_path(root,key_for(po,lot_id))
 return validate_plan(read_json(p)) if p.exists() else None

def ensure_plan(root,plan):
 plan=validate_plan(plan);p=plan_path(root,plan['lot_key'])
 if p.exists():
  if validate_plan(read_json(p))!=plan:raise DataError('Saved lot plan is locked. Load the existing lot or use a new Lot ID.')
 else:atomic_json(p,plan)
 atomic_json(Path(root)/'lots'/'active.json',{'lot_key':plan['lot_key']})
 return plan

def active_plan(root):
 p=Path(root)/'lots'/'active.json'
 return validate_plan(read_json(plan_path(root,read_json(p)['lot_key']))) if p.exists() else None

def all_plans(root):
 return [validate_plan(read_json(p)) for p in sorted((Path(root)/'lots').glob('*.json')) if p.name!='active.json']

def identity(meta):return str(meta['sn']).strip().upper(),mac(meta['mac'])

def history(root):
 # Fail closed on unreadable history and conflicting duplicate UUIDs.
 rows=[];seen={}
 for p in sorted(Path(root).glob('*/result.json')):
  r=read_json(p);i=r['id']
  if i in seen:
   if r!=seen[i]:raise DataError('Conflicting record identifier; repair history.')
   continue
  seen[i]=r;rows.append(r)
 return sorted(rows,key=lambda r:(r.get('start_time') or r.get('time') or '',r['id']))

def complete_sample(r):
 if r.get('record_state')!='complete' or r.get('overall') not in ('PASS','FAIL') or r['meta'].get('engineering_sample'):return False
 rows=r['rows']
 if any(x['result'] in ('ERROR','INCOMPLETE','SKIP') for x in rows):return False
 if not set(STAGE_NAMES)<=set(x['stage'] for x in rows):return False
 # Wrong/unverified DUT cannot be counted even if it reached the final stage.
 return all(any(x['stage']=='Final Identity' and x['item']==item and x['result']=='PASS' for x in rows) for item in ('Final SN','Final MAC'))

def progress(plan,records):
 plan=validate_plan(plan);units={};attempts=0;errors=0;retests=0;first='';last=''
 for r in records:
  meta=r['meta']
  if meta.get('engineering_sample') or (meta.get('lot_plan') or {}).get('lot_key')!=plan['lot_key']:continue
  if validate_plan(meta['lot_plan'])!=plan:raise DataError('Record lot plan differs from locked plan.')
  sn,mm=identity(meta);k=(sn,mm);attempts+=1
  if k in units:retests+=1
  u=units.setdefault(k,{'sn':sn,'mac':mm,'attempts':0,'result':'','first_result':'','latest_result':'','fail_seen':False})
  u['attempts']+=1;u['latest_result']=r['overall']
  if any(x['result']=='FAIL' for x in r['rows']):u['fail_seen']=True
  if complete_sample(r):
   if not u['first_result']:u['first_result']=r['overall']
   # Any completed nonconforming test remains a FAIL for QA review; never erase it.
   u['result']='FAIL' if u['fail_seen'] or u['result']=='FAIL' else 'PASS'
  else:
   errors+=1
   if u['result'] and u['fail_seen']:u['result']='FAIL'
  t=r.get('start_time') or r.get('time') or ''
  if not first:first=t
  last=max(last,r.get('end_time') or r.get('time') or '')
 passed=sum(u['result']=='PASS' for u in units.values());failed=sum(u['result']=='FAIL' for u in units.values())
 done=passed+failed
 return dict(completed=done,passed=passed,failed=failed,remaining=max(0,plan['required_sample']-done),
  attempts=attempts,retests=retests,errors=errors,status='COMPLETED' if done>=plan['required_sample'] else 'IN PROGRESS' if attempts else 'NOT STARTED',
  first=first,last=last,units=units)

def check_start(meta,plan,records):
 pair=identity(meta)
 for r in records:
  old=r['meta'];p=identity(old)
  if (pair[0]==p[0])!=(pair[1]==p[1]):raise DataError('Historical SN / MAC collision.')
  if not plan or old.get('engineering_sample') or pair!=p:continue
  old_plan=old.get('lot_plan')
  if old_plan and old_plan['po']==plan['po'] and old_plan['lot_key']!=plan['lot_key']:
   raise DataError('DUT already assigned to another inspection lot of this PO.')
 if not plan:return None
 s=progress(plan,records);u=s['units'].get(pair)
 if s['status']=='COMPLETED' and not (u and u['result']):
  raise DataError('Lot inspection quantity completed. New DUT blocked; retest existing DUT or select a new lot.')
 return u

class StationLock:
 """OS releases the advisory lock on process exit; do not delete the lockfile."""
 def __init__(self,root):
  p=Path(root)/'.station.lock';p.parent.mkdir(parents=True,exist_ok=True)
  self.f=p.open('a+b')
  try:
   if self.f.tell()==0:self.f.write(b'0');self.f.flush()
   self.f.seek(0)
   import os
   if os.name=='nt':
    import msvcrt;msvcrt.locking(self.f.fileno(),msvcrt.LK_NBLCK,1)
   else:
    import fcntl;fcntl.flock(self.f,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except OSError:
   self.f.close();raise DataError('Records are in use by another program instance.')
 def close(self):
  if not self.f.closed:self.f.close()
