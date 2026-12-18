"""Stage-specific rules, automatic judgments, and operator checkpoints."""
import datetime as dt,time,copy
from requests.exceptions import RequestException
from core import *
from web_client import net_eval

STAGE_NAMES=['Ethernet','System','LTE / SIM','Initial Power','PSE Output','Battery Enable','Door Switch','Battery Inspection','Solar Removal','AC Removal','Battery Shutdown','Final Identity']

def now():return dt.datetime.now().astimezone().isoformat(timespec='seconds')
class Engine:
 def __init__(self,client,meta,settings,network,prompt,notify=lambda *a:None,wait=time.sleep,stopped=lambda:False):
  self.c=client; self.meta=meta;self.s=validate_settings(settings);self.network=network;self.prompt=prompt;self.notify=notify;self.wait=wait;self.stopped=stopped;self.rows=[];self.snapshots=[];self.summary={};self.phase='Setup';self.enabled=False
 def check_stop(self):
  if self.stopped():raise Abort('Operator stopped test')
 def row(self,item,expected,actual,result):
  r=dict(stage=self.phase,item=item,expected=str(expected),actual=str(actual),result=result,time=now());self.rows.append(r);self.notify('row',r);return result
 def eq(self,item,actual,expected):return self.row(item,expected,actual,'PASS' if actual==expected else 'FAIL')
 def capture(self,name,d):
  self.snapshots.append(dict(stage=self.phase,name=name,time=now(),data=dict(d)))
  return d
 def step(self,name):self.check_stop();self.phase=name;self.notify('stage',name)
 def prompt_user(self,text,button):
  self.check_stop();instruction={'stage':self.phase,'text':text,'button':button}
  self.capture('Operator instruction',instruction);self.prompt(instruction);self.check_stop()
  self.capture('Operator acknowledged',{'button':button})
 def poll(self,fn,condition,fields=(),target=''):
  # 11 reads, up to ten one-second inter-read waits (HTTP latency is additional).
  for i in range(11):
   self.check_stop();d=fn();self.check_stop()
   if fields:
    sample={k:d[k] for k in fields};self.capture('Poll sample',{'attempt':i+1,**sample})
    self.notify('poll',f"Reading {i+1}/11 | "+' / '.join(f'{k}: {v}' for k,v in sample.items())+f' | Target: {target}')
   if condition(d):return d
   if i<10:self.wait(1)
  return d
 def checks(self,d,idx,expected):
  for i,e in zip(idx,expected):self.eq(MPS[i],d[MPS[i]],e)
 def battery_rules(self,b):
  s=self.s
  for k,unit,desc,fn in [('SOC','%',f"{s['soc_min']} <= x < {s['soc_max']} %",lambda x:s['soc_min']<=x<s['soc_max']),('SOH','%',f"= {s['soh']} %",lambda x:x==s['soh']),('Pack Voltage','mV',f"{s['pack_min']} <= x <= {s['pack_max']}",lambda x:s['pack_min']<=x<=s['pack_max']),('Minimum Cell Voltage','mV',f"> {s['cell_min']}",lambda x:x>s['cell_min']),('Maximum Cell Voltage','mV',f"< {s['cell_max']}",lambda x:x<s['cell_max'])]:
   self.row(k,desc,b[k],'PASS' if fn(number(b[k],unit)) else 'FAIL')
 def skip(self,stage,reason,item='Stage not tested'):
  self.phase=stage;self.row(item,'Test required',reason,'SKIP')
 def read(self,name,fn):
  self.check_stop()
  try:d=self.capture(name,fn())
  except (DataError,RequestException) as e:
   self.row(name,'Readable current DUT data',str(e) if isinstance(e,DataError) else type(e).__name__,'ERROR')
   return None
  self.check_stop();return d
 def battery_inspection(self):
  # Inspect numeric telemetry now; BMSID is judged separately after AC removal.
  b=self.read('Battery ON',self.c.battery)
  if b is None:
   for k in ('SOC','SOH','Pack Voltage','Minimum Cell Voltage','Maximum Cell Voltage'):
    self.row(k,'Valid Battery ON telemetry','Battery data unavailable','SKIP')
   return
  self.summary.update({'Battery SOC':b['SOC'],'Battery SOH':b['SOH']})
  self.battery_rules(b)
 def bmsid_inspection(self):
  self.notify('stage','AC Removal — reading BMSID before Battery Shutdown')
  pre=self.read('BMSID MPS precheck',self.c.mps)
  if pre is None or pre['Battery Power']!='YES':
   self.row('BMSID data availability','Readable identifier','Battery ON not verified','SKIP')
   return
  b=None
  for attempt in range(16):
   self.check_stop()
   try:
    b=self.capture('Late BMSID data sample',self.c.battery())
    state='Available' if b['BMSID'].strip() else 'Waiting'
   except (DataError,RequestException) as e:
    b=None;state='Read unavailable: '+(str(e) if isinstance(e,DataError) else type(e).__name__)
    self.capture('BMSID read attempt',{'attempt':attempt+1,'status':state})
   self.check_stop();self.notify('poll',f'BMSID: {state} | {attempt*2}/30 s')
   if b is not None and b['BMSID'].strip():break
   if attempt<15:self.wait(2)
  identifier=b['BMSID'].strip() if b is not None else ''
  self.summary['Battery SN']=identifier
  self.row('BMSID data availability','Readable identifier',identifier or ('Empty after 30 s' if b is not None else 'No readable data after 30 s'),'PASS' if identifier else 'FAIL')
 def removal_phase(self,stage,field,button,instruction):
  self.step(stage)
  pre=self.read(stage+' precheck',self.c.mps)
  if pre is None or pre['RMDU Power']!='YES' or pre['Battery Power']!='YES':
   if pre is not None:
    self.row('Removal safety','RMDU and Battery present','RMDU='+pre['RMDU Power']+' / Battery='+pre['Battery Power'],'ERROR')
   self.row(field,'NO','Removal not authorized','SKIP')
   return
  self.prompt_user(instruction,button)
  def safe_read():
   d=self.capture(stage+' MPS sample',self.c.mps())
   if d['RMDU Power']!='YES' or d['Battery Power']!='YES':
    raise DataError('Removal safety: RMDU or Battery power lost; keep remaining power connected')
   return d
  m=self.read(stage+' readback',lambda:self.poll(safe_read,lambda d:d[field]=='NO',(field,),'NO'))
  if m is not None:self.eq(field,m[field],'NO')
  else:self.row(field,'NO','Current status not verified','SKIP')
 def shutdown_phase(self,sn,mm):
  self.step('Battery Shutdown')
  self.check_stop()
  self.notify('stage','Battery Shutdown — checking identity and RMDU power, then sending command')
  trace_start=len(getattr(self.c,'login_trace',[]))
  try:response=self.c.shutdown(sn,mm)
  except (DataError,RequestException) as e:
   trace=getattr(self.c,'login_trace',[])[trace_start:]
   pre=next((e for e in trace if e.get('method')=='PRECHECK'),None)
   post=next((e for e in trace if e.get('method')=='POST'),None)
   if pre:self.capture('Shutdown Precheck MPS',pre)
   if post:self.row('Shutdown command','HTTP response; OFF requires readback','POST attempted; HTTP '+str(post['http'])+', redirect '+post['redirect'],'ERROR')
   else:self.row('Shutdown command','POST after valid precheck','NOT SENT'+(' | '+pre['reason'] if pre and pre['decision']=='blocked' else ''),'ERROR')
   self.row('Shutdown diagnostic','Command accepted',str(e) if isinstance(e,DataError) else type(e).__name__,'ERROR')
   # No repeated POST. Final independent identity read is allowed.
   return False
  trace=getattr(self.c,'login_trace',[])[trace_start:]
  pre=next((e for e in trace if e.get('method')=='PRECHECK'),None)
  if pre:
   self.capture('Shutdown Precheck MPS',pre)
   self.row('Shutdown precheck','RMDU/Battery YES','Allowed | A(1)='+pre['Adapter Efuse A(1)']+' / B(1)='+pre['Battery Efuse B(1)'],'RECORD')
  self.row('Shutdown request','HTTP response only; OFF requires readback','POST HTTP '+str(response),'RECORD')
  self.notify('stage',f'Battery Shutdown — waiting {self.s["shutdown_wait"]} s')
  self.wait(self.s['shutdown_wait']);self.check_stop()
  # One POST. MPS alone judges OFF; 20 additional one-second read-only retries.
  m=None
  for attempt in range(21):
   self.check_stop()
   try:m=self.capture('Shutdown MPS',self.c.mps())
   except (DataError,RequestException) as e:
    m=None;self.capture('Shutdown MPS read attempt',{'attempt':attempt+1,'status':str(e) if isinstance(e,DataError) else type(e).__name__})
   self.check_stop()
   if m is not None:
    self.notify('poll',f"Battery OFF verification {attempt+1}/21 | Battery Power: {m['Battery Power']} / RMDU Power: {m['RMDU Power']}")
    if m['RMDU Power']!='YES' or m['Battery Power']=='NO':break
   else:self.notify('poll',f'Battery OFF verification {attempt+1}/21 | MPS read unavailable')
   if attempt<20:self.wait(1)
  if m is None:
   self.row('Battery OFF verification','MPS Battery Power NO','Current MPS unavailable','ERROR');return False
  off=m['Battery Power']=='NO'
  self.row('Battery OFF verification','MPS Battery Power NO',m['Battery Power'],'PASS' if off else 'FAIL')
  self.enabled=not off
  if m['RMDU Power']!='YES':self.row('Shutdown safety','RMDU Power YES','RMDU Power '+m['RMDU Power'],'ERROR')
  return off
 def run(self):
  try:
   if self.meta.get('engineering_sample'):self.row('Engineering sample mode','Production mode','Non-release inspection','INCOMPLETE')
   self.step('Ethernet'); n=self.capture('Windows route / adapter',self.network(self.meta['ip'])); ok=net_eval(n);self.summary['Ethernet Speed']=str(n['SpeedBps']/1000000)+' Mbps';self.row('Link Speed / Status','100 Mbps / Up',self.summary['Ethernet Speed']+' / '+n['Status'],'PASS' if ok else 'FAIL')
   if not (n.get('OperationalStatus')==1 if 'OperationalStatus' in n else n.get('Status')=='Up'):raise DataError('Ethernet link is down; DUT route unavailable')
   self.step('System');d=self.capture('System',self.c.system());self.row('Web Login','Valid MPS status','HTTP 200','PASS');sn=d['Serial Number']; mm=mac(d['MAC Address']);self.summary.update({'FW':d['Firmware Version'],'MCU FW':d['MCU FW Version'],'Web SN':sn,'Web MAC':mm})
   self.row('SN format','15 ASCII letters/digits, both types',sn,'PASS' if valid_sn(sn) else 'FAIL');a=self.eq('SN match',sn,self.meta['sn']);b=self.eq('MAC match',mm,mac(self.meta['mac']))
   if a!='PASS' or b!='PASS':raise DataError('DUT identity mismatch; controls blocked')
   self.eq('FW',d['Firmware Version'],self.meta['FW']);self.row('MCU FW','Record only',d['MCU FW Version'],'RECORD')
   self.c.check_maps()
   self.step('LTE / SIM');lte,sim=lte_states(d);self.summary.update({'LTE Module':lte,'SIM Card':sim,'IMEI':d.get('LTE Module (IMEI)',''),'ICCID':d.get('SIM ICCID','')});self.row('LTE Module','Record only',lte,'RECORD');self.row('SIM Card','Record only',sim,'RECORD')
   self.step('Initial Power')
   m=self.read('Initial MPS',self.c.mps)
   initial_ok=False
   if m is not None:
    if m['Battery Power']=='YES' or m[MPS[6]]=='YES':self.enabled=True
    self.checks(m,range(7),['YES','YES','YES','NO','YES','NO','NO'])
    if self.s['check_outage']:self.eq(MPS[20],m[MPS[20]],'NO')
    initial_ok=[m[k] for k in MPS[:7]]==['YES','YES','YES','NO','YES','NO','NO']
   self.step('PSE Output')
   m=self.read('Loaded MPS',self.c.mps)
   loaded_ok=False
   if m is not None:
    if m['Battery Power']=='YES' or m[MPS[6]]=='YES':self.enabled=True
    self.checks(m,[0,1,2,3,4],['YES','YES','YES','NO','YES']);self.checks(m,range(10,14),['YES']*4)
    for k in MPS[16:20]:self.row(k,f"{self.s['pse_min']} <= x <= {self.s['pse_max']} W",m[k],'PASS' if self.s['pse_min']<=number(m[k])<=self.s['pse_max'] else 'FAIL')
    loaded_ok=[m[k] for k in MPS[:7]]==['YES','YES','YES','NO','YES','NO','NO']
   battery_on=False
   if initial_ok and loaded_ok:
    self.step('Battery Enable');self.enabled=True
    self.prompt_user('Turn ON the physical Battery Switch. Keep AC, RMDU and Solar connected. Then click CHECK BATTERY ON.','CHECK BATTERY ON')
    m=self.read('Battery ON attempt 1',lambda:self.poll(self.c.mps,lambda d:d['Battery Power']=='YES',('Battery Power',),'YES'))
    if m is not None and m['Battery Power']!='YES':
     self.prompt_user('Battery Power is still NO. Verify the physical Battery Switch is ON. Keep all external supplies connected. Click RECHECK BATTERY ON once ready.','RECHECK BATTERY ON')
     m=self.read('Battery ON attempt 2',lambda:self.poll(self.c.mps,lambda d:d['Battery Power']=='YES',('Battery Power',),'YES'))
    if m is not None:
     self.capture('Battery ON MPS',m);self.checks(m,range(4),['YES']*4)
     battery_on=m['Battery Power']=='YES'
     # A confirmed NO means dependent testing is skipped, no command is necessary.
     if not battery_on and m[MPS[6]]=='NO':self.enabled=False
   else:self.skip('Battery Enable','Initial/loaded supply state not verified; operator action blocked')
   if battery_on:
    self.step('Door Switch')
    self.prompt_user('Leave the door open and release the Door Switch. Click CHECK DOOR OPEN.','CHECK DOOR OPEN')
    b=self.read('Door OPEN',lambda:self.poll(self.c.battery,lambda d:d['LID'].lower()=='opened',('LID',),'OPENED'))
    if b is not None:self.eq('Door open',b['LID'].lower(),'opened')
    self.prompt_user('Press and HOLD the Door Switch by hand. Click CHECK DOOR CLOSED. Keep holding until the next instruction appears.','CHECK DOOR CLOSED')
    b=self.read('Door CLOSED',lambda:self.poll(self.c.battery,lambda d:d['LID'].lower()=='closed',('LID',),'closed'))
    if b is not None:self.eq('Door closed',b['LID'].lower(),'closed')
    self.step('Battery Inspection');self.battery_inspection()
    self.removal_phase('Solar Removal','Solar Panel Power','CHECK SOLAR REMOVAL','Release the Door Switch. Remove Solar VDC input ONLY using the approved fixture. Keep AC, RMDU and Battery connected. Click CHECK SOLAR REMOVAL.')
    self.removal_phase('AC Removal','Adapter Power','CHECK AC REMOVAL','Remove AC input ONLY using the approved fixture. Keep RMDU and Battery connected. Click CHECK AC REMOVAL. BMSID will be checked before automatic Battery Shutdown.')
    self.bmsid_inspection()
    self.shutdown_phase(sn,mm)
   else:
    for st in ('Door Switch','Battery Inspection','Solar Removal','AC Removal','Battery Shutdown'):self.skip(st,'Battery ON not verified; dependent test not executed')
   self.step('Final Identity')
   d=self.read('Final identity',self.c.system)
   if d is not None:
    self.eq('Final SN',d['Serial Number'],self.meta['sn']);self.eq('Final MAC',mac(d['MAC Address']),mac(self.meta['mac']))
   self.check_stop()
  except Abort as e:self.row('Test completion','Completed',str(e) or 'Operator stopped','INCOMPLETE')
  except Exception as e:
   # Do not log request URLs, credentials, token or response bodies.
   self.row('Test completion','Completed',str(e) if isinstance(e,DataError) else type(e).__name__,'ERROR')
  last_phase=self.phase
  visited={r['stage'] for r in self.rows}
  for stage in STAGE_NAMES:
   if stage not in visited:self.skip(stage,'Not executed after earlier block or stop: '+last_phase)
  self.phase=last_phase
  if hasattr(self.c,'login_trace'):
   for i,event in enumerate(self.c.login_trace,1):self.capture('HTTP trace '+str(i),event)
  if self.enabled:self.phase='Safety';self.row('Battery safety','Disabled verified','Not verified; keep external power, contact engineer','ERROR')
  return dict(meta=self.meta,settings=self.s,rows=self.rows,snapshots=self.snapshots,summary=self.summary,overall=overall(self.rows),version=VERSION)
