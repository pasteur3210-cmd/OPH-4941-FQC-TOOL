"""Two per-test workbooks and a rebuildable cumulative master. No secret inputs."""
import os, json, uuid, datetime as dt, tempfile, re
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter
from core import atomic_json,VERSION,result_counts,MPS

def safe(v):
 if isinstance(v,str) and v.startswith(('=','+','-','@')):return "'"+v
 return v

def sheet(wb,name,headers,rows):
 ws=wb.active if wb.active.title=='Sheet' else wb.create_sheet();ws.title=name
 ws.append(headers)
 for row in rows:ws.append([safe(v) for v in row])
 for c in ws[1]:c.fill=PatternFill('solid',fgColor='163A5F');c.font=Font(color='FFFFFF',bold=True);c.alignment=Alignment(wrap_text=True)
 for r in ws.iter_rows(min_row=2):
  for c in r:
   c.alignment=Alignment(vertical='top',wrap_text=True)
   if ws.cell(1,c.column).value in ('LTE IMEI','SIM ID (ICCID)') or (ws.cell(1,1).value=='Parameter' and c.column==2 and ws.cell(c.row,1).value in ('LTE IMEI','SIM ID (ICCID)')):
    c.number_format='@'
   if c.value=='SKIP':c.font=Font(bold=True,color='735A0A');c.fill=PatternFill('solid',fgColor='FFF1CF')
   if c.value in ('PASS','FAIL','ERROR','INCOMPLETE'):
    c.font=Font(bold=True,color='17643B' if c.value=='PASS' else '9C2525');c.fill=PatternFill('solid',fgColor='E2F0E6' if c.value=='PASS' else 'FCE8E6')
 for i,col in enumerate(ws.columns,1):ws.column_dimensions[get_column_letter(i)].width=min(62,max(14,max(len(str(c.value or '')) for c in col)+2))
 ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions;ws.sheet_view.showGridLines=False
 return ws

def save(wb,path):
 path=Path(path); fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.xlsx');os.close(fd)
 try:wb.save(tmp);os.replace(tmp,path)
 finally:
  if os.path.exists(tmp):os.unlink(tmp)

def stage_results(r):
 from core import overall
 from engine import STAGE_NAMES
 legacy=['Ethernet','System','LTE / SIM','Initial Power','PSE Output','Battery Enable','Door Switch','Battery Inspection','Battery Shutdown','AC to RMDU','Final Shipping']
 stages=STAGE_NAMES if tuple(map(int,r['version'].split('.'))) >= (1,0,6) else legacy
 out={}
 for s in stages:
  rows=[x for x in r['rows'] if x['stage']==s];out[s]=('SKIP' if not rows or all(x['result']=='SKIP' for x in rows) else 'RECORD' if all(x['result']=='RECORD' for x in rows) else overall(rows))
 return out

def display_time(value):
 # Excel has no timezone-aware datetime type; preserve original wall time and
 # keep full offset-bearing ISO values in result.json.
 if not value:return ''
 try:return dt.datetime.fromisoformat(value).strftime('%Y/%m/%d %H:%M:%S')
 except (ValueError,TypeError):return str(value)

def measured(r,stage,item):
 # Never substitute an initial/late snapshot for an actual judged measurement.
 return next((x['actual'] for x in r['rows'] if x['stage']==stage and x['item']==item and x['result'] in ('PASS','FAIL')), '')

def numeric_measurement(value,unit=''):
 if not value:return ''
 try:return float(value.removesuffix(unit).strip())
 except ValueError:return value

def identifier(value,lengths):
 # Only actual numeric identifiers belong in identifier fields; raw Web values
 # (including absence/status strings) remain in JSON and the detail snapshots.
 value=str(value or '').strip()
 return value if len(value) in lengths and re.fullmatch(r'[0-9]+',value) else ''

def summary_data(r):
 m=r['meta'];s=r['summary']
 d={'Test End Time':display_time(r.get('end_time') or r.get('time')),'PO':m.get('po',''),'DUT SN':m['sn'],'DUT MAC':m['mac'],'Overall Result':r['overall'],'Program Version':r['version'],'Product':'OPH-4941','Mode':'Engineering sample' if m.get('engineering_sample') else 'Production','Operator':m.get('operator',''),'Test Start Time':display_time(r.get('start_time')),'Test Duration (sec)':r.get('duration_sec',''),'FW':s.get('FW',''),'MCU FW':s.get('MCU FW',''),'Ethernet Speed':s.get('Ethernet Speed',''),'Battery SN (BMSID)':s.get('Battery SN',''),'Battery SOC':s.get('Battery SOC',''),'Battery SOH':s.get('Battery SOH',''),'LTE Module':s.get('LTE Module',''),'LTE IMEI':identifier(s.get('IMEI'),(15,)),'SIM Card':s.get('SIM Card',''),'SIM ID (ICCID)':identifier(s.get('ICCID'),(19,20))}
 for k in MPS[16:20]:d[k]=numeric_measurement(measured(r,'PSE Output',k))
 for k in ('Pack Voltage','Minimum Cell Voltage','Maximum Cell Voltage'):d['Battery '+k+' (mV)']=numeric_measurement(measured(r,'Battery Inspection',k),'mV')
 if tuple(map(int,r['version'].split('.'))) >= (1,0,10):
  d.update({'SN Start':m.get('sn_start',''),'SN End':m.get('sn_end',''),'MAC Start':m.get('mac_start',''),'MAC End':m.get('mac_end','')})
 if m.get('lot_plan'):
  p=m['lot_plan'];d.update({'Lot ID':p['lot_id'],'Lot Quantity':p['lot_quantity'],'Standard Sample Qty':p['standard_sample'],'Required Sample Qty':p['required_sample'],'Sampling Mode':p['sampling_mode'],'Sampling Reference':p['sampling_reference']})
 d.update(stage_results(r));d['Failure Summary']='; '.join(x['stage']+' / '+x['item']+': '+x['actual']+' (expected '+x['expected']+')' for x in r['rows'] if x['result'] in ('FAIL','ERROR','INCOMPLETE'));d.update({k+' Count':v for k,v in result_counts(r['rows']).items()});d['Skip Summary']='; '.join(x['stage']+' / '+x['item']+': '+x['actual'] for x in r['rows'] if x['result']=='SKIP');return d

def detail_rows(r):
 return [[s['stage'],s['name'],s['time'],k,v] for s in r['snapshots'] for k,v in s['data'].items()]

def write_pair(r,directory):
 d=summary_data(r);w=Workbook();sheet(w,'Summary',['Parameter','Value'],list(d.items()));save(w,directory/'Test_Record_Summary.xlsx')
 w=Workbook();sheet(w,'Identity',['Parameter','Value'],list(d.items()));sheet(w,'Judgments',['Stage','Item','Expected','Actual','Result','Time'],[[x[k] for k in ('stage','item','expected','actual','result','time')] for x in r['rows']]);sheet(w,'Web and PC Snapshots',['Stage','Source','Time','Parameter','Value'],detail_rows(r));sheet(w,'Settings',['Setting','Value'],list(r['settings'].items()));save(w,directory/'Detail_Check_Info.xlsx')

def rebuild_master(root,candidate=None):
 data=[];ids=set()
 for p in sorted(Path(root).glob('*/result.json')):
  r=json.loads(p.read_text(encoding='utf-8'))
  if candidate is not None and r['id']==candidate['id']:r=candidate
  if r.get('record_state')!='complete':continue
  if r['id'] in ids:continue
  ids.add(r['id']);data.append(summary_data(r))
 if not data:
  target=Path(root)/'FQC_Master_Record.xlsx'
  if target.exists():
   w=Workbook();sheet(w,'All Tests',['Test End Time','PO','DUT SN','DUT MAC','Overall Result','Program Version'],[]);save(w,target)
  return
 w=Workbook();keys=list(dict.fromkeys(k for d in data for k in d));sheet(w,'All Tests',keys,[[d.get(k,'') for k in keys] for d in data]);save(w,Path(root)/'FQC_Master_Record.xlsx')

def rebuild_lots(root,candidate=None):
 from lot_tracking import all_plans,history,progress
 plans=all_plans(root)
 if not plans:return
 records=history(root);records=[candidate if candidate is not None and r['id']==candidate['id'] else r for r in records];w=Workbook();data=[];units=[]
 for p in plans:
  s=progress(p,records)
  data.append([p['po'],p['lot_id'],p['lot_quantity'],p['standard_sample'],p['required_sample'],p['sampling_mode'],p['sampling_reference'],s['completed'],s['passed'],s['failed'],s['remaining'],s['retests'],s['errors'],s['status'],display_time(s['first']),display_time(s['last'])])
  for u in s['units'].values():units.append([p['po'],p['lot_id'],u['sn'],u['mac'],u['attempts'],u['first_result'],u['latest_result'],u['result'] or 'NOT COUNTED',u['fail_seen']])
 sheet(w,'Lots',['PO','Lot ID','Lot Quantity','Standard Sample Qty','Required Sample Qty','Sampling Mode','Sampling Reference','Completed Qty','PASS Qty','FAIL Qty','Remaining Qty','Retest Attempts','Invalid Attempts','Inspection Status','Start Time','Last Test Time'],data)
 sheet(w,'Units',['PO','Lot ID','SN','MAC','Attempts','First Completed Result','Latest Result','Counted Result','FAIL Seen'],units)
 save(w,Path(root)/'FQC_Lot_Summary.xlsx')

def write_logs(r,directory):
 for filename in ('execution.log','test.log','debug.log'):
  with (directory/filename).open('w',encoding='utf-8') as f:
   f.write(f'OPH-4941 V{VERSION} | {r["id"]} | {r["overall"]}\n')
   for x in r['rows']:f.write(' | '.join(str(x[k]) for k in ('time','stage','item','expected','actual','result'))+'\n')
   if filename=='debug.log':f.write(json.dumps(r['snapshots'],ensure_ascii=False,indent=2))

def persist(root,r):
 root=Path(root);r['id']=uuid.uuid4().hex;r['time']=dt.datetime.now().astimezone().isoformat(timespec='seconds');sn=re.sub('[^A-Za-z0-9_-]','_',r['meta']['sn'])[:32];directory=root/(sn+'_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+r['id'][:8]);directory.mkdir(parents=True)
 r['record_state']='pending';atomic_json(directory/'result.json',r);atomic_json(directory/'settings_snapshot.json',r['settings'])
 try:
  write_pair(r,directory);write_logs(r,directory)
  # Keep the authoritative JSON pending until both aggregate exports succeed.
  candidate=dict(r,record_state='complete');rebuild_master(root,candidate);rebuild_lots(root,candidate)
  r['record_state']='complete';atomic_json(directory/'result.json',r)
 except Exception as e:
  r['record_state']='pending';r['overall']='ERROR';r['rows'].append(dict(stage='Record',item='File save',expected='Complete',actual=type(e).__name__,result='ERROR',time=r['time']));atomic_json(directory/'result.json',r)
  try:write_pair(r,directory)
  except Exception:pass
  # If an aggregate write failed after the other succeeded, remove this pending
  # record from the successfully writable aggregate; locked files are repaired later.
  for rebuild in (rebuild_master,rebuild_lots):
   try:rebuild(root)
   except Exception:pass
  try:write_logs(r,directory)
  except Exception:pass
 return directory

def repair_records(root):
 """Re-create pending report pairs as ERROR, never silently upgrade old tests."""
 root=Path(root);repaired=[]
 for p in sorted(root.glob('*/result.json')):
  r=json.loads(p.read_text(encoding='utf-8'))
  if r.get('record_state')=='complete':continue
  r['overall']='ERROR'
  if not any(x['stage']=='Record' and x['result']=='ERROR' for x in r['rows']):r['rows'].append(dict(stage='Record',item='Recovered interrupted record',expected='Complete',actual='Recovered; retest required',result='ERROR',time=r['time']))
  atomic_json(p,r);write_pair(r,p.parent);r['record_state']='complete';atomic_json(p,r);repaired.append(p)
 try:rebuild_master(root);rebuild_lots(root)
 except Exception:
  for p in repaired:
   r=json.loads(p.read_text(encoding='utf-8'));r['record_state']='pending';atomic_json(p,r)
  for rebuild in (rebuild_master,rebuild_lots):
   try:rebuild(root)
   except Exception:pass
  raise
 return len(repaired)
