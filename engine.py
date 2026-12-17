"""Stage-specific rules, automatic judgments, and operator checkpoints."""
import datetime as dt,time,copy
from core import *
from web_client import net_eval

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
 def off_check(self,m,b,external=True):
  self.eq('Battery Power',m['Battery Power'],'NO')
  if external:self.checks(m,[0,1,2],['YES']*3)
  for k,unit in [('SOC','%'),('SOH','%'),('Pack Voltage','mV'),('Pack Current','mA')]:
   self.row(k,'0 '+unit,b[k],'PASS' if number(b[k],unit)==0 else 'FAIL')
 def run(self):
  try:
   if self.meta.get('engineering_sample'):self.row('Engineering sample mode','Production mode','Non-release inspection','INCOMPLETE')
   self.step('Ethernet'); n=self.capture('Windows route / adapter',self.network(self.meta['ip'])); ok=net_eval(n);self.summary['Ethernet Speed']=str(n['SpeedBps']/1000000)+' Mbps';self.row('Link Speed / Status','100 Mbps / Up',self.summary['Ethernet Speed']+' / '+n['Status'],'PASS' if ok else 'FAIL')
   if not ok:raise DataError('Ethernet precondition failed')
   self.step('System');d=self.capture('System',self.c.system());self.row('Web Login','Valid MPS status','HTTP 200','PASS');sn=d['Serial Number']; mm=mac(d['MAC Address']);self.summary.update({'FW':d['Firmware Version'],'MCU FW':d['MCU FW Version'],'Web SN':sn,'Web MAC':mm})
   self.row('SN format','15 ASCII letters/digits, both types',sn,'PASS' if valid_sn(sn) else 'FAIL');a=self.eq('SN match',sn,self.meta['sn']);b=self.eq('MAC match',mm,mac(self.meta['mac']))
   if a!='PASS' or b!='PASS':raise DataError('DUT identity mismatch; controls blocked')
   self.eq('FW',d['Firmware Version'],self.meta['FW']);self.row('MCU FW','Record only',d['MCU FW Version'],'RECORD')
   self.c.check_maps()
   self.step('LTE / SIM');lte,sim=lte_states(d);self.summary.update({'LTE Module':lte,'SIM Card':sim,'IMEI':d.get('LTE Module (IMEI)',''),'ICCID':d.get('SIM ICCID','')});self.row('LTE Module','Record only',lte,'RECORD');self.row('SIM Card','Record only',sim,'RECORD')
   self.step('Initial Power');m=self.capture('Initial MPS',self.c.mps());self.checks(m,[0,1,2,3],['YES','YES','YES','NO']);self.checks(m,[4,5,6],['YES','NO','NO'])
   if self.s['check_outage']:self.eq(MPS[20],m[MPS[20]],'NO')
   if any(m[MPS[i]]!=e for i,e in enumerate(['YES','YES','YES','NO','YES','NO','NO'])):raise DataError('Initial supply precondition failed')
   self.step('PSE Output');m=self.capture('Loaded MPS',self.c.mps());self.checks(m,[0,1,2,3,4],['YES','YES','YES','NO','YES']);self.checks(m,range(10,14),['YES']*4)
   for k in MPS[16:20]:self.row(k,f"{self.s['pse_min']} <= x <= {self.s['pse_max']} W",m[k],'PASS' if self.s['pse_min']<=number(m[k])<=self.s['pse_max'] else 'FAIL')
   self.step('Battery Enable');self.enabled=True
   self.prompt_user('Turn ON the physical Battery Switch. Keep AC, RMDU and Solar connected. Then click CHECK BATTERY ON.','CHECK BATTERY ON')
   m=self.capture('Battery ON attempt 1',self.poll(self.c.mps,lambda d:d['Battery Power']=='YES',('Battery Power',),'YES'))
   if m['Battery Power']!='YES':
    # A premature acknowledgement is not a final product failure. Offer one bounded retry.
    self.prompt_user('Battery Power is still NO. Verify the physical Battery Switch is ON. Keep all external supplies connected. Click RECHECK BATTERY ON once ready.','RECHECK BATTERY ON')
    m=self.capture('Battery ON attempt 2',self.poll(self.c.mps,lambda d:d['Battery Power']=='YES',('Battery Power',),'YES'))
   self.capture('Battery ON MPS',m);self.checks(m,range(4),['YES']*4)
   if m['Battery Power']!='YES':raise DataError('Battery not detected after recheck; cannot perform battery inspection')
   self.step('Door Switch');self.prompt_user('Leave the door open and release the Door Switch. Click CHECK DOOR OPEN.','CHECK DOOR OPEN');b=self.capture('Door OPEN',self.poll(self.c.battery,lambda d:d['LID'].lower()=='opened',('LID',),'OPENED'));self.eq('Door open',b['LID'].lower(),'opened')
   self.prompt_user('Press and HOLD the Door Switch by hand. Click CHECK DOOR CLOSED. Keep holding until the next instruction appears.','CHECK DOOR CLOSED');b=self.capture('Door CLOSED',self.poll(self.c.battery,lambda d:d['LID'].lower()=='closed',('LID',),'closed'));self.eq('Door closed',b['LID'].lower(),'closed')
   self.step('Battery Inspection');b=self.capture('Battery ON',self.c.battery());self.summary.update({'Battery SN':b['BMSID'],'Battery SOC':b['SOC'],'Battery SOH':b['SOH']});self.battery_rules(b)
   if not b['BMSID']:self.row('BMSID data availability','Readable identifier','Empty','ERROR')
   self.step('Battery Shutdown')
   self.prompt_user('Release the Door Switch. Keep AC, RMDU and Solar connected. Click SHUTDOWN BATTERY to let the tool disable the battery.','SHUTDOWN BATTERY')
   self.notify('stage','Battery Shutdown — checking identity and external power, then sending command')
   trace_start=len(getattr(self.c,'login_trace',[]))
   try:
    response=self.c.shutdown(sn,mm)
   except Exception:
    trace=getattr(self.c,'login_trace',[])[trace_start:]
    pre=next((e for e in trace if e.get('method')=='PRECHECK'),None)
    post=next((e for e in trace if e.get('method')=='POST'),None)
    if pre:self.capture('Shutdown Precheck MPS',pre)
    if post:
     self.row('Shutdown command','HTTP response; OFF requires readback','POST attempted; HTTP '+str(post['http'])+', redirect '+post['redirect'],'ERROR')
    else:
     self.row('Shutdown command','POST after valid precheck','NOT SENT'+(' | '+pre['reason'] if pre and pre['decision']=='blocked' else ''),'ERROR')
    raise
   trace=getattr(self.c,'login_trace',[])[trace_start:]
   pre=next((e for e in trace if e.get('method')=='PRECHECK'),None)
   if pre:
    self.capture('Shutdown Precheck MPS',pre)
    self.row('Shutdown precheck','AC/RMDU/Solar/Battery YES','Allowed | A(1)='+pre['Adapter Efuse A(1)']+' / B(1)='+pre['Battery Efuse B(1)'],'RECORD')
   self.row('Shutdown request','HTTP response only; OFF requires readback','POST HTTP '+str(response),'RECORD')
   self.notify('stage',f'Battery Shutdown — waiting {self.s["shutdown_wait"]} s')
   self.wait(self.s['shutdown_wait']);self.check_stop()
   # One POST only. Allow ten additional one-second READ-only retries for telemetry lag.
   for attempt in range(11):
    self.check_stop();m=self.capture('Shutdown MPS',self.c.mps());b=self.capture('Shutdown Battery',self.c.battery());self.check_stop()
    off=m['Battery Power']=='NO' and all(m[k]=='YES' for k in MPS[:3]) and all(number(b[k],unit)==0 for k,unit in [('SOC','%'),('SOH','%'),('Pack Voltage','mV'),('Pack Current','mA')])
    self.notify('poll',f"Battery OFF verification {attempt+1}/11 | MPS: {m['Battery Power']} / SOC: {b['SOC']} / Voltage: {b['Pack Voltage']} / A(1): {m[MPS[4]]} / B(1): {m[MPS[6]]}")
    # After OFF, wait for the normal adapter-priority source state too.
    if off and [m[k] for k in MPS[4:7]]==['YES','NO','NO']:break
    if attempt<10:self.wait(1)
   before=len(self.rows);self.off_check(m,b);self.enabled=not all(r['result']=='PASS' for r in self.rows[before:])
   if self.enabled:raise DataError('Shutdown not verified; do not remove AC')
   # Separate confirmed Battery OFF from source priority; block AC removal on mismatch.
   self.row('Battery OFF verification','MPS NO and Battery readings zero','Verified','PASS')
   before=len(self.rows);self.checks(m,[4,5,6],['YES','NO','NO'])
   if any(r['result']!='PASS' for r in self.rows[before:]):raise DataError('Battery OFF verified but normal Adapter source not verified; do not remove AC')
   self.step('AC to RMDU');self.prompt_user('Battery shutdown verified. Remove AC IN ONLY using the approved fixture. Keep RMDU and Solar connected. Then click CHECK RMDU SWITCHING.','CHECK RMDU SWITCHING');m=self.capture('AC removed',self.poll(self.c.mps,lambda d:d[MPS[0]]=='NO' and d[MPS[5]]=='YES',('Adapter Power','RMDU Efuse R(1)'),'NO / YES'));self.checks(m,[0,1,2,3,4,5,6],['NO','YES','YES','NO','NO','YES','NO'])
   if self.s['check_outage']:self.eq(MPS[20],m[MPS[20]],'YES')
   if self.s['check_rmdu_pse']:self.checks(m,range(10,14),['YES','YES','NO','NO'])
   self.step('Final Shipping');self.eq('Battery Power',m['Battery Power'],'NO')
   self.off_check(m,self.capture('Final Battery',self.c.battery()),False)
   d=self.capture('Final identity',self.c.system());self.eq('Final SN',d['Serial Number'],sn);self.eq('Final MAC',mac(d['MAC Address']),mm);self.check_stop()
  except Abort as e:self.row('Test completion','Completed',str(e) or 'Operator stopped','INCOMPLETE')
  except Exception as e:
   # Do not log request URLs, credentials, token or response bodies.
   self.row('Test completion','Completed',str(e) if isinstance(e,DataError) else type(e).__name__,'ERROR')
  if hasattr(self.c,'login_trace'):
   for i,event in enumerate(self.c.login_trace,1):self.capture('HTTP trace '+str(i),event)
  if self.enabled:self.row('Battery safety','Disabled verified','Not verified; keep external power, contact engineer','ERROR')
  return dict(meta=self.meta,settings=self.s,rows=self.rows,snapshots=self.snapshots,summary=self.summary,overall=overall(self.rows),version=VERSION)
