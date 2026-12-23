"""Stage-specific rules, automatic judgments, and operator checkpoints."""
import datetime as dt,time,copy,subprocess
from requests.exceptions import RequestException
from core import *
from web_client import net_eval

STAGE_NAMES=['Ethernet','System','LTE / SIM','Initial Power','PSE Output','Battery Enable','Door Switch','Battery Inspection','Solar Removal','AC Removal','Battery Shutdown','Final Identity']

READY_TIMEOUT=120
READY_INTERVAL=3

def now():return dt.datetime.now().astimezone().isoformat(timespec='seconds')
class RangeRejected(Exception):pass
class ReadyTimeout(DataError):pass
class Engine:
 def __init__(self,client,meta,settings,network,prompt,notify=lambda *a:None,wait=time.sleep,stopped=lambda:False,ack=lambda _:False,ready_network=None):
  self.c=client; self.meta=meta;self.s=validate_settings(settings);self.network=network;self.ready_network=ready_network or (lambda ip,timeout:network(ip));self.prompt=prompt;self.notify=notify;self.wait=wait;self.stopped=stopped;self.rows=[];self.snapshots=[];self.summary={};self.phase='Setup';self.enabled=False;self.ack=ack;self.action_id=0
 def check_stop(self):
  if self.stopped():raise Abort('Operator stopped test')
 def row(self,item,expected,actual,result):
  r=dict(stage=self.phase,item=item,expected=str(expected),actual=str(actual),result=result,time=now());self.rows.append(r);self.notify('row',r);return result
 def eq(self,item,actual,expected):return self.row(item,expected,actual,'PASS' if actual==expected else 'FAIL')
 def capture(self,name,d):
  self.snapshots.append(dict(stage=self.phase,name=name,time=now(),data=dict(d)))
  return d
 def step(self,name):self.check_stop();self.phase=name;self.notify('stage',name)
 def dut_ready(self):
  # Readiness is preflight only: do not add a passing judgment or consume a formal stage.
  # Only readability + stable identity are required; incorrect FW/identity/LTE/SIM,
  # power states and non-100M link speeds still receive their original formal judgments.
  self.check_stop();started=time.monotonic();slept=0;attempt=0;streak=0;previous=None
  def elapsed():return max(slept,time.monotonic()-started)
  def guard():
   self.check_stop()
   remaining=READY_TIMEOUT-elapsed()
   if remaining<=0:raise ReadyTimeout('DUT Ready timeout after 120 s; no formal inspection or control executed')
   return remaining
  def event(step,status):
   data=dict(attempt=attempt,step=step,status=status,elapsed_sec=round(elapsed(),1),timeout_sec=READY_TIMEOUT,stable_reads=streak)
   self.capture('DUT Ready progress',data);self.notify('ready_progress',data)
  self.notify('ready_start',{'timeout_sec':READY_TIMEOUT})
  self.capture('DUT Ready start',{'timeout_sec':READY_TIMEOUT,'retry_interval_sec':READY_INTERVAL,'required_reads':2})
  try:
   while True:
    guard();attempt+=1
    try:
     event('Ethernet','Checking physical link')
     n=self.ready_network(self.meta['ip'],min(25,guard()));guard();net_eval(n)
     if not (n.get('OperationalStatus')==1 if 'OperationalStatus' in n else n.get('Status')=='Up'):
      raise DataError('Ethernet link not UP')
     event('Ethernet','UP (speed judged in Step 01)')
     d=self.c.boot_probe(guard,event);guard()
     identity=(d['sn'],mac(d['mac']))
     streak=streak+1 if previous==identity else 1;previous=identity
     event('Fresh Web / MPS status',f'Valid sample {streak}/2')
     if streak>=2:
      data={'attempts':attempt,'elapsed_sec':round(elapsed(),1),'stable_reads':streak,'status':'READY'}
      self.capture('DUT Ready complete',data);self.notify('ready_end',data)
      return
    except (Abort,ReadyTimeout):raise
    except (DataError,RequestException,subprocess.TimeoutExpired,OSError,ValueError) as e:
     streak=0;previous=None
     # Keep errors safe: never serialize URLs, credentials, response bodies or command output.
     event('Waiting',str(e) if isinstance(e,DataError) else type(e).__name__)
    remaining=guard();pause=min(READY_INTERVAL,remaining);self.wait(pause);slept+=pause
  except (Abort,ReadyTimeout) as e:
   data={'attempts':attempt,'elapsed_sec':round(elapsed(),1),'status':'STOPPED' if isinstance(e,Abort) else 'TIMEOUT'}
   self.capture('DUT Ready end',data)
   raise
 def action(self,text,button,fn,field,target,baseline,guard=lambda d:True):
  # Only a fresh non-target -> target transition with two consecutive reads passes.
  self.check_stop();self.action_id+=1
  token=self.action_id
  instruction={'stage':self.phase,'text':text,'button':button,'token':token,'field':field,'target':target}
  self.capture('Operator instruction',instruction);self.prompt(instruction)
  count=0;elapsed=0;errors=0;streak=0;last=None;armed=baseline is not None and baseline!=target;manual=False
  started=time.monotonic();reminded=False;recoveries=0;next_recovery=self.s['recovery_threshold']
  can_recover=callable(getattr(self.c,'recover_session',None))
  def clock():return max(elapsed,time.monotonic()-started)
  def recover(reason):
   nonlocal recoveries,streak,errors,next_recovery
   streak=0
   # Keep retrying only the read-only reconnect, never use unverified identity.
   while recoveries<self.s['recovery_attempts']:
    self.check_stop();recoveries+=1
    info=dict(instruction,attempt=recoveries,maximum=self.s['recovery_attempts'],reason=reason,previous=last or 'Unavailable')
    self.capture('Recovery start',{**info,'elapsed_sec':round(clock(),1)})
    self.notify('recovery_start',info)
    def progress(step,status):
     event=dict(info,step=step,status=status);self.capture('Recovery progress',event);self.notify('recovery_progress',event)
    try:
     self.c.recover_session(self.meta['sn'],self.meta['mac'],self.s['ping_count'],self.check_stop,progress)
     self.check_stop()
    except RecoveryBlocked:raise
    except (DataError,RequestException) as e:
     reason=str(e) if isinstance(e,DataError) else type(e).__name__
     self.capture('Recovery failed',dict(info,error=reason));self.notify('recovery_progress',dict(info,step='Recovery',status='Failed: '+reason))
     continue
    self.capture('Recovery complete',dict(info,status='Awaiting fresh read'))
    self.notify('recovery_end',dict(info,manual=manual))
    errors=0;next_recovery=clock()+self.s['recovery_threshold']
    return
   raise RecoveryBlocked('Web recovery exhausted; current state not verified; keep remaining power connected')
  try:
   while True:
    self.check_stop()
    if not manual and self.ack(token):
     manual=True;self.capture('Operator acknowledged',{'button':button,'token':token});self.notify('action_check',token)
    count+=1
    try:d=fn()
    except (DataError,RequestException) as e:
     errors+=1;streak=0;self.capture('Action read error',{'attempt':count,'error':str(e) if isinstance(e,DataError) else type(e).__name__})
     self.check_stop()
     if can_recover and (getattr(e,'status',None)==401 or errors>=3 or (not manual and clock()>=next_recovery)):
      recover('HTTP 401' if getattr(e,'status',None)==401 else '3 consecutive read errors' if errors>=3 else 'Readback still unstable at recovery threshold')
     elif errors>=3:raise DataError('Live action status unavailable after 3 consecutive reads')
     else:self.notify('poll','Web status unavailable; retrying (no automatic PASS)')
    else:
     self.check_stop();errors=0
     if not guard(d):raise DataError('Action safety: required supply lost; keep remaining power connected')
     value=d[field].lower() if field=='LID' else d[field]
     if value!=target:armed=True;streak=0
     elif armed:streak+=1
     if count==1 or value!=last or streak==2 or manual or count%60==0 or recoveries:
      self.capture('Action sample',dict(d,attempt=count,transition_armed=armed,stable_reads=streak,recovery_attempts=recoveries))
     last=value
     suffix=' | Still waiting' if clock()>=self.s['operator_wait'] else ''
     self.notify('poll',f'{field}: {value} | Target: {target} | {streak}/2'+suffix+'\nENTER to check')
     if streak>=2:
      self.capture('Action completion',{'button':button,'mode':'manual' if manual else 'automatic','result':'PASS','recovery_attempts':recoveries})
      return d,True
     if manual and (value!=target or not armed):
      self.capture('Action completion',{'button':button,'mode':'manual','result':'FAIL','reason':'Target or transition not verified'})
      return d,False
     if can_recover and not manual and clock()>=next_recovery:
      if recoveries>=self.s['recovery_attempts']:
       raise RecoveryBlocked('State still not verified after recovery limit; keep remaining power connected')
      recover(f'{field}: {value}; stable target {target} not verified')
    if not reminded and clock()>=self.s['operator_wait']:
     reminded=True;self.notify('reminder',dict(instruction,seconds=int(clock())))
    self.wait(1);elapsed+=1
  finally:self.notify('action_end',token)
 def action_result(self,item,d,ok,target,field):
  if d is None:return self.row(item,target,'Current status unavailable','ERROR')
  actual=d[field].lower() if field=='LID' else d[field]
  return self.row(item,target,actual if ok or actual!=target else actual+' (transition not verified)','PASS' if ok else 'FAIL')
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
  for k,unit,desc,fn in [('SOC','%',f"{s['soc_min']} <= x < {s['soc_max']} %",lambda x:s['soc_min']<=x<s['soc_max']),('SOH','%',f"{s['soh']} <= x <= 100 %",lambda x:s['soh']<=x<=100),('Pack Voltage','mV',f"{s['pack_min']} <= x <= {s['pack_max']}",lambda x:s['pack_min']<=x<=s['pack_max']),('Minimum Cell Voltage','mV',f"> {s['cell_min']}",lambda x:x>s['cell_min']),('Maximum Cell Voltage','mV',f"< {s['cell_max']}",lambda x:x<s['cell_max'])]:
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
  if b is not None:
   self.phase='Door Switch';self.eq('Door released',b['LID'].lower(),'opened');self.phase='AC Removal'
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
  if pre[field]!='YES':
   self.row(field,'YES → NO',pre[field]+' (already removed before instruction)','FAIL');return
  try:
   m,ok=self.action(instruction,button,self.c.mps,field,'NO',pre[field],lambda d:d['RMDU Power']=='YES' and d['Battery Power']=='YES')
   self.action_result(field,m,ok,'NO',field)
  except RecoveryBlocked:raise
  except (DataError,RequestException) as e:
   self.row('Removal safety' if 'safety' in str(e) else stage+' readback','Readable safe state',str(e),'ERROR')
   self.row(field,'NO','Current status not verified','SKIP')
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
  self.eq('RMDU-only Adapter Power',m['Adapter Power'],'NO')
  self.eq('RMDU-only Solar Panel Power',m['Solar Panel Power'],'NO')
  self.eq('RMDU-only RMDU Power',m['RMDU Power'],'YES')
  if off and m['Adapter Power']==m['Solar Panel Power']=='NO' and m['RMDU Power']=='YES':
   self.checks(m,range(10,14),['YES','YES','NO','NO'])
  else:
   for k in MPS[10:14]:self.row(k,'RMDU-only load shedding','RMDU-only supply not verified','SKIP')
  return off
 def run(self):
  started=now();tick=time.monotonic()
  try:
   if self.meta.get('engineering_sample'):self.row('Engineering sample mode','Production mode','Non-release inspection','INCOMPLETE')
   ranges=validate_ranges(self.meta);self.meta.update(ranges)
   self.dut_ready()
   self.step('Ethernet'); n=self.capture('Windows route / adapter',self.network(self.meta['ip'])); ok=net_eval(n);self.summary['Ethernet Speed']=str(n['SpeedBps']/1000000)+' Mbps';self.row('Link Speed / Status','100 Mbps / Up',self.summary['Ethernet Speed']+' / '+n['Status'],'PASS' if ok else 'FAIL')
   if not (n.get('OperationalStatus')==1 if 'OperationalStatus' in n else n.get('Status')=='Up'):raise DataError('Ethernet link is down; DUT route unavailable')
   self.step('System');d=self.capture('System',self.c.system());self.row('Web Login','Valid MPS status','HTTP 200','PASS');sn=d['Serial Number']; mm=mac(d['MAC Address']);self.summary.update({'FW':d['Firmware Version'],'MCU FW':d['MCU FW Version'],'Web SN':sn,'Web MAC':mm})
   self.row('SN format','15 ASCII letters/digits, both types',sn,'PASS' if valid_sn(sn) else 'FAIL');a=self.eq('SN match',sn,self.meta['sn']);b=self.eq('MAC match',mm,mac(self.meta['mac']))
   if a!='PASS' or b!='PASS':raise DataError('DUT identity mismatch; controls blocked')
   if any(ranges.values()):
    sr=self.row('SN range',ranges['sn_start']+' - '+ranges['sn_end'],sn,'PASS' if sn_in_range(sn,ranges) else 'FAIL')
    mr=self.row('MAC range',ranges['mac_start']+' - '+ranges['mac_end'],mm,'PASS' if mac_in_range(mm,ranges) else 'FAIL')
    if sr!='PASS' or mr!='PASS':raise RangeRejected()
   else:
    self.row('SN range','Production range required','Not provided (engineering sample)','RECORD')
    self.row('MAC range','Production range required','Not provided (engineering sample)','RECORD')
   self.eq('FW',d['Firmware Version'],self.meta['FW']);self.row('MCU FW','Record only',d['MCU FW Version'],'RECORD')
   self.c.check_maps()
   self.step('LTE / SIM');lte,sim=lte_states(d);self.summary.update({'LTE Module':lte,'SIM Card':sim,'IMEI':d.get('LTE Module (IMEI)',''),'ICCID':d.get('SIM ICCID','')});self.eq('LTE Module',lte,'Detected');self.eq('SIM Card',sim,'Detected')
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
    try:
     m,ok=self.action('Turn Battery Switch ON. Keep AC, RMDU and Solar connected. Auto detection.','CHECK BATTERY ON',self.c.mps,'Battery Power','YES',m['Battery Power'],lambda d:all(d[k]=='YES' for k in MPS[:3]))
    except RecoveryBlocked:raise
    except (DataError,RequestException) as e:self.row('Battery ON readback','Readable safe state',str(e),'ERROR');m=None;ok=False
    if m is not None:
     self.capture('Battery ON MPS',m);self.checks(m,range(3),['YES']*3);self.action_result('Battery Power',m,ok,'YES','Battery Power')
     battery_on=ok
     if not battery_on and m['Battery Power']=='NO' and m[MPS[6]]=='NO':self.enabled=False
   else:self.skip('Battery Enable','Initial/loaded supply state not verified; operator action blocked')
   if battery_on:
    self.step('Door Switch')
    b=self.read('Door OPEN',self.c.battery)
    if b is not None:self.eq('Door open',b['LID'].lower(),'opened')
    try:
     instruction='Press and HOLD the Door Switch until the next instruction appears.' if b and b['LID'].lower()=='opened' else 'Release the Door Switch until OPENED is detected, then press and HOLD until the next instruction.'
     b2,ok=self.action(instruction,'CHECK DOOR CLOSED',self.c.battery,'LID','closed',b['LID'].lower() if b else None)
     self.action_result('Door closed',b2,ok,'closed','LID')
    except RecoveryBlocked:raise
    except (DataError,RequestException) as e:self.row('Door closed','closed',str(e),'ERROR')
    self.step('Battery Inspection');self.battery_inspection()
    self.removal_phase('Solar Removal','Solar Panel Power','CHECK SOLAR REMOVAL','Release Door Switch. Remove ONLY Solar VDC using approved fixture. Keep AC, RMDU and Battery connected.')
    self.removal_phase('AC Removal','Adapter Power','CHECK AC REMOVAL','Remove ONLY AC using approved fixture. Keep RMDU and Battery connected. BMSID then automatic Battery Shutdown.')
    self.bmsid_inspection()
    self.shutdown_phase(sn,mm)
   else:
    for st in ('Door Switch','Battery Inspection','Solar Removal','AC Removal','Battery Shutdown'):self.skip(st,'Battery ON not verified; dependent test not executed')
   self.step('Final Identity')
   d=self.read('Final identity',self.c.system)
   if d is not None:
    self.eq('Final SN',d['Serial Number'],self.meta['sn']);self.eq('Final MAC',mac(d['MAC Address']),mac(self.meta['mac']))
   self.check_stop()
  except RangeRejected:pass
  except ReadyTimeout as e:self.row('DUT Ready','Valid link and two fresh Web/MPS reads within 120 s',str(e),'ERROR')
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
  return dict(meta=self.meta,settings=self.s,rows=self.rows,snapshots=self.snapshots,summary=self.summary,overall=overall(self.rows),version=VERSION,start_time=started,end_time=now(),duration_sec=round(time.monotonic()-tick,1))
