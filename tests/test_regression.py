import copy,json,re
from pathlib import Path
import pytest
from core import *
from engine import Engine
from web_client import WebClient,net_eval,ethernet
from records import persist,rebuild_master
from openpyxl import load_workbook
F=Path(__file__).parent/'fixtures'
def raw(n):return (F/(n+'.txt')).read_text(encoding='utf-8')
def mp(n):return parse_mps(raw(n))
def bt(n):return parse_battery(raw(n))
SN='OPH494100000001';MAC='3872C0112233'; META=dict(ip='192.168.1.1',sn=SN,mac=MAC,operator='QA',po='PO',FW='OPH-4941_R0.0.16p6')
NET=dict(Name='乙太網路 5',InterfaceIndex=12,IPAddress='192.168.1.34',NextHop='0.0.0.0',MediaType='802.3',Status='Up',SpeedBps=100000000)
@pytest.mark.parametrize('name,expected',[('no_solar',['YES','YES','NO','NO']),('initial',['YES','YES','YES','NO']),('enabled',['YES']*4),('shutdown',['YES','YES','YES','NO']),('rmdu',['NO','YES','YES','NO'])])
def test_mps(name,expected):
 d=mp(name);assert len(d)==21;assert list(d.values())[:4]==expected;assert d[MPS[20]]==('YES' if name=='rmdu' else 'NO')
@pytest.mark.parametrize('name,lid,soc',[('door_open','OPENED','100%'),('door_closed','closed','100%'),('battery_off','OPENED','0%')])
def test_battery(name,lid,soc):
 d=bt(name);assert len(d)==14;assert d['LID']==lid;assert d['SOC']==soc;assert d['BMSID']=='SIB4801526E1400'
def test_empty_bmsid():
 a=raw('battery_off').splitlines();a[1]='';d=parse_battery('\r\n'.join(a)+'\r\n');assert d['BMSID']=='' and d['SOH']=='0%'
@pytest.mark.parametrize('name,parser',[('initial',parse_mps),('door_open',parse_battery)])
@pytest.mark.parametrize('mode',['missing','extra','html','garbage'])
def test_bad_payload(name,parser,mode):
 a=raw(name).splitlines()
 if mode=='missing':a.pop(5)
 if mode=='extra':a.append('0')
 if mode=='html':a[0]='<html>login</html>'
 if mode=='garbage':a[0]='???'
 with pytest.raises(DataError):parser('\n'.join(a))
@pytest.mark.parametrize('page,ids',[('mps_page',MPS_IDS),('battery_page',BAT_IDS)])
def test_mapping(page,ids):
 verify_mapping(raw(page),ids)
 with pytest.raises(DataError):verify_mapping(raw(page),list(reversed(ids)))
def test_system():
 d=parse_system(raw('system'));assert d['Firmware Version']==META['FW'];assert d['MCU FW Version']=='2.17';assert d['Serial Number']=='3872c0112233';assert d['DHCP Server']=='Disabled';assert d['Attain IP Protocol']=='Fixed IP';assert lte_states(d)==('Not Detected','Unable to Check')
@pytest.mark.parametrize('d,l,s',[({'LTE Module (usb0)':'Connected'},'Detected','Unknown'),({'LTE Module (IMEI)':'123456789012345','SIM ICCID':'1234567890123456789'},'Detected','Detected'),({'LTE Module (IMEI)':'No device'},'Not Detected','Unable to Check'),({'LTE Module (usb0)':'garbage'},'Unknown','Unable to Check'),({'LTE Module (usb0)':'Connected','SIM ICCID':'No SIM'},'Detected','Not Detected'),({'LTE Module (usb0)':'Connected','LTE IPv4 Address':'10.1.2.3','GNSS Location':'some location'},'Detected','Unknown')])
def test_lte(d,l,s):assert lte_states(d)==(l,s)
@pytest.mark.parametrize('sn,ok',[(SN,True),('A'*15,False),('1'*15,False),(SN[:-1],False),(SN+'A',False),('!' +SN[1:],False),('Ａ'+SN[1:],False)])
def test_sn(sn,ok):assert valid_sn(sn)==ok
@pytest.mark.parametrize('field,value,result',[('SOC','44.9%','FAIL'),('SOC','45%','PASS'),('SOC','49.9%','PASS'),('SOC','50%','FAIL'),('SOH','99%','FAIL'),('SOH','100%','PASS'),('Pack Voltage','38999mV','FAIL'),('Pack Voltage','39000mV','PASS'),('Pack Voltage','54150mV','PASS'),('Pack Voltage','54151mV','FAIL'),('Minimum Cell Voltage','2500mV','FAIL'),('Minimum Cell Voltage','2501mV','PASS'),('Maximum Cell Voltage','3649mV','PASS'),('Maximum Cell Voltage','3650mV','FAIL')])
def test_boundaries(field,value,result):
 e=Engine(None,META,DEFAULTS,None,None);d=bt('door_closed');d[field]=value;e.battery_rules(d);assert next(x['result'] for x in e.rows if x['item']==field)==result
@pytest.mark.parametrize('key,val',[('soc_min',50),('soh',101),('pse_min',41),('pack_min',60000),('cell_min',3650),('shutdown_wait',0),('operator_wait',1.5),('soc_max',float('nan')),('check_outage',1)])
def test_invalid_settings(key,val):
 with pytest.raises(DataError):validate_settings(dict(DEFAULTS,**{key:val}))
def test_settings_roundtrip(tmp_path):
 p=tmp_path/'config.json';assert load_settings(p)==DEFAULTS;s=dict(DEFAULTS,soc_min=40);atomic_json(p,s);assert load_settings(p)==s;p.write_text('bad');
 with pytest.raises(ValueError):load_settings(p)
@pytest.mark.parametrize('speed,status,ok',[(100000000,'Up',True),(10000000,'Up',False),(1000000000,'Up',False),(100000000,'Disconnected',False)])
def test_net(speed,status,ok):assert net_eval(dict(NET,SpeedBps=speed,Status=status))==ok
@pytest.mark.parametrize('change',[{'InterfaceIndex':0},{'MediaType':'Native 802.11'},{'NextHop':'192.168.1.254'},{'SpeedBps':None}])
def test_bad_net(change):
 with pytest.raises(DataError):net_eval(dict(NET,**change))
class Fake:
 def __init__(self,actual=False,change=None):self.stage=0;self.bcalls=0;self.post=0;self.actual=actual;self.change=change or {};self.system_calls=0
 def system(self):
  self.system_calls+=1;d=parse_system(raw('system'));d['Serial Number']=self.change.get('sn',SN);return d
 def check_maps(self):pass
 def mps(self):
  names=['initial','initial','enabled','solar_removed','ac_removed','shutdown'];name=names[self.stage];d=mp('enabled' if self.stage in (3,4) else 'shutdown' if self.stage==5 else name)
  if self.stage>=3:d['Solar Panel Power']='NO'
  if self.stage>=4:d['Adapter Power']='NO'
  if self.stage>=4:d['Adapter Efuse A(1)']='NO';d['RMDU Efuse R(1)']='YES'
  if not self.actual and self.stage==1:
   for k in MPS[16:20]:d[k]='35'
  d.update(self.change.get(name,{}));return d
 def battery(self):
  if self.stage>=5:d=bt('battery_off');d.update(self.change.get('battery_off',{}));return d
  self.bcalls+=1;d=bt('door_open' if self.bcalls==1 else 'door_closed');
  if not self.actual:d['SOC']='47%'
  d.update(self.change.get('battery_on',{}));return d
 def shutdown(self,sn,mm):
  d=self.mps()
  if any(d[k]!='YES' for k in ('RMDU Power','Battery Power')):raise DataError('Shutdown blocked')
  self.post+=1;self.stage=5;return 302
 def notify(self,k,v):
  if k=='stage':
   if v=='PSE Output':self.stage=1
   elif v=='Battery Enable':self.stage=2
   elif v=='Solar Removal':self.stage=3
   elif v=='AC Removal':self.stage=4

def run(f=None,settings=None,prompt=lambda _:None):
 f=f or Fake();waits=[];e=Engine(f,dict(META),settings or DEFAULTS,lambda _:NET,prompt,f.notify,waits.append);r=e.run();return r,f,waits

def test_full_pass():
 r,f,w=run();assert r['overall']=='PASS';assert f.post==1;assert w==[10];assert r['summary']['Battery SOC']=='47%';assert r['summary']['Battery SN']=='SIB4801526E1400';assert not any(x['result']=='FAIL' for x in r['rows']);assert len(r['snapshots'])>=10

def test_actual_fixture_fail():
 r,f,w=run(Fake(actual=True));assert r['overall']=='FAIL';assert f.post==1;assert r['summary']['Battery SOC']=='100%';assert any(x['item']=='SOC' and x['result']=='FAIL' for x in r['rows']);assert not any(x['stage']=='AC Removal' and 'Output Power' in x['item'] for x in r['rows'])
@pytest.mark.parametrize('value,expected',[('29','FAIL'),('30','PASS'),('40','PASS'),('41','FAIL')])
def test_pse_bounds(value,expected):
 r,_,_=run(Fake(change={'initial':{MPS[16]:value}}));assert next(x['result'] for x in r['rows'] if x['item']==MPS[16])==expected

def test_pse_efuse_fail():
 r,_,_=run(Fake(change={'initial':{MPS[10]:'NO'}}));assert r['overall']=='FAIL'
def test_shutdown_mismatch():
 r,f,_=run(Fake(change={'shutdown':{'Battery Power':'YES'}}));assert r['overall']=='ERROR';assert f.post==1;assert any(x['stage']=='Final Identity' and x['result']=='PASS' for x in r['rows']);assert any(x['item']=='Battery OFF verification' and x['result']=='FAIL' for x in r['rows'])
@pytest.mark.parametrize('change',[{'SOC':'47%'},{'Pack Voltage':'52500mV'}])
def test_stale_battery_page_ignored(change):
 class Later(Fake):
  def battery(self):
   assert not self.post,'No Battery Status reads after shutdown'
   return super().battery()
 r,f,_=run(Later(change={'battery_off':change}));assert r['overall']=='PASS';assert f.post==1
def test_identity_mismatch():
 r,f,_=run(Fake(change={'sn':'OTHER0000000001'}));assert r['overall']=='ERROR';assert f.post==0

def test_door_stuck():
 r,f,_=run(Fake(change={'battery_on':{'LID':'OPENED'}}));assert r['overall']=='FAIL';assert f.post==1

def test_stop():
 def stop(_):raise Abort()
 r,f,_=run(prompt=stop);assert r['overall']=='ERROR';assert f.post==0;assert any(x['item']=='Battery safety' for x in r['rows'])

def test_optional_rmdu():
 r,_,_=run(settings=dict(DEFAULTS,check_outage=True,check_rmdu_pse=True));assert r['overall']=='PASS'

def test_records(tmp_path):
 r,_,_=run();p=persist(tmp_path,r);assert r['record_state']=='complete';assert len(list(p.glob('*.xlsx')))==2
 w=load_workbook(p/'Test_Record_Summary.xlsx');d=dict(w.active.values);assert d['Battery SOC']=='47%';assert d['Overall Result']=='PASS';assert 'Pack Voltage' not in d
 w=load_workbook(p/'Detail_Check_Info.xlsx');assert any(row[1]=='Pack Voltage' for row in w['Judgments'].values)
 r2,_,_=run(Fake(actual=True));persist(tmp_path,r2);rebuild_master(tmp_path);w=load_workbook(tmp_path/'FQC_Master_Record.xlsx');assert w.active.max_row==3;assert r['id']!=r2['id']

def test_record_failure(tmp_path,monkeypatch):
 import records
 def fail(*a):raise PermissionError()
 monkeypatch.setattr(records,'rebuild_master',fail);r,_,_=run();p=persist(tmp_path,r);assert r['overall']=='ERROR';assert json.loads((p/'result.json').read_text())['record_state']=='pending';assert dict(load_workbook(p/'Test_Record_Summary.xlsx').active.values)['Overall Result']=='ERROR'

def test_post_guard(monkeypatch):
 c=WebClient('192.168.1.1','test','secret');calls=[];monkeypatch.setattr(c,'system',lambda:dict(parse_system(raw('system')),**{'Serial Number':SN}));monkeypatch.setattr(c,'mps',lambda:mp('enabled'));monkeypatch.setattr(c,'get',lambda _:raw('battery_page'))
 class R:status_code=302;headers={'Location':'/rrph_battery.htm'}
 def post(url,**kw):calls.append((url,kw));return R()
 monkeypatch.setattr(c.session,'post',post);assert c.shutdown(SN,MAC)==302;assert len(calls)==1;assert calls[0][1]['data']['csrftoken']=='FIXTURE_TOKEN';assert not calls[0][1]['allow_redirects']
 with pytest.raises(DataError):c.shutdown('wrong',MAC)
 assert len(calls)==1
@pytest.mark.parametrize('code',[401,302,500])
def test_get_http_errors(monkeypatch,code):
 c=WebClient('192.168.1.1','test','secret');c.logged_in=True;monkeypatch.setattr(c.session,'get',lambda *a,**k:type('R',(),{'status_code':code,'headers':{}})())
 with pytest.raises(DataError):c.get('/status.htm')

def test_ethernet_json_mock(monkeypatch):
 import web_client
 d=dict(NET,IfType=6,OperationalStatus=1,ReceiveBps=100000000,DestinationPrefix='192.168.1.0/24')
 calls=[]
 def run_ps(args,**kwargs):
  calls.append(args);return type('P',(),{'returncode':0,'stdout':json.dumps(d,ensure_ascii=False)})()
 monkeypatch.setattr(web_client.subprocess,'run',run_ps);assert ethernet('192.168.1.1')['Name']=='乙太網路 5';assert '192.168.1.1' in calls[0][-1];assert 'Find-NetRoute' in calls[0][-1]
 d['DestinationPrefix']='192.168.2.0/24'
 with pytest.raises(DataError):ethernet('192.168.1.1')
@pytest.mark.parametrize('change',[{'IfType':71},{'OperationalStatus':2},{'ReceiveBps':10000000}])
def test_net_numeric_guards(change):
 d=dict(NET,IfType=6,OperationalStatus=1,ReceiveBps=100000000);d.update(change)
 if change.get('IfType'):
  with pytest.raises(DataError):net_eval(d)
 else:assert not net_eval(d)

def test_login_error_page():
 with pytest.raises(DataError):parse_system('<html><title>401 Unauthorized</title></html>')
def test_system_legacy_lte_html():
 s=raw('system').replace('LTE Module (IMEI)','LTE Module (usb0)').replace('No device','Connected',1).replace('No LTE module','')
 d=parse_system(s);assert lte_states(d)==('Detected','Unknown')

def test_shutdown_form_missing_token(monkeypatch):
 c=WebClient('192.168.1.1','test','secret');monkeypatch.setattr(c,'system',lambda:dict(parse_system(raw('system')),**{'Serial Number':SN}));monkeypatch.setattr(c,'mps',lambda:mp('enabled'));monkeypatch.setattr(c,'get',lambda _:raw('battery_page').replace('name="csrftoken"','name="other"'));monkeypatch.setattr(c.session,'post',lambda *a,**k:pytest.fail('Must not POST'))
 with pytest.raises(DataError):c.shutdown(SN,MAC)
def test_shutdown_unsafe_power(monkeypatch):
 c=WebClient('192.168.1.1','test','secret');monkeypatch.setattr(c,'system',lambda:dict(parse_system(raw('system')),**{'Serial Number':SN}));monkeypatch.setattr(c,'mps',lambda:dict(mp('enabled'),**{'RMDU Power':'NO'}));monkeypatch.setattr(c.session,'post',lambda *a,**k:pytest.fail('Must not POST'))
 with pytest.raises(DataError):c.shutdown(SN,MAC)
def test_shutdown_timeout_no_retry(monkeypatch):
 import requests
 c=WebClient('192.168.1.1','test','secret');calls=[];monkeypatch.setattr(c,'system',lambda:dict(parse_system(raw('system')),**{'Serial Number':SN}));monkeypatch.setattr(c,'mps',lambda:mp('enabled'));monkeypatch.setattr(c,'get',lambda _:raw('battery_page'))
 def post(*a,**k):calls.append(1);raise requests.Timeout()
 monkeypatch.setattr(c.session,'post',post)
 with pytest.raises(requests.Timeout):c.shutdown(SN,MAC)
 assert len(calls)==1

@pytest.mark.parametrize('field,value',[('Serial Number','OTHER0000000001'),('MAC Address','3872c0112234')])
def test_final_identity_mismatch(field,value):
 class Later(Fake):
  def system(self):
   d=super().system()
   if self.post:d[field]=value
   return d
 r,f,_=run(Later());assert r['overall']=='FAIL';assert any(x['stage']=='Final Identity' and x['result']=='FAIL' for x in r['rows'])
def test_repair_pending(tmp_path,monkeypatch):
 import records
 original=records.rebuild_master
 def fail(*a):raise PermissionError()
 monkeypatch.setattr(records,'rebuild_master',fail);r,_,_=run();p=persist(tmp_path,r);assert r['overall']=='ERROR';monkeypatch.setattr(records,'rebuild_master',original)
 assert records.repair_records(tmp_path)==1;assert records.repair_records(tmp_path)==0
 assert dict(load_workbook(p/'Test_Record_Summary.xlsx').active.values)['Overall Result']=='ERROR';assert load_workbook(tmp_path/'FQC_Master_Record.xlsx').active.max_row==2

def test_engineering_sample_not_release():
 f=Fake();e=Engine(f,dict(META,engineering_sample=True),DEFAULTS,lambda _:NET,lambda _:None,f.notify,lambda _:None);r=e.run();assert r['overall']=='INCOMPLETE';assert f.post==1

class BatteryNotReady(Fake):
 def __init__(self):super().__init__();self.ready=False
 def mps(self):
  d=super().mps()
  if self.stage==2 and not self.ready:d['Battery Power']='NO'
  return d

def test_early_ack_battery_recheck_success():
 f=BatteryNotReady();prompts=[]
 def action(p):
  prompts.append(p['button'])
  if p['button']=='RECHECK BATTERY ON':f.ready=True
 r,_,w=run(f,prompt=action)
 assert r['overall']=='PASS' and f.post==1
 assert prompts[:2]==['CHECK BATTERY ON','RECHECK BATTERY ON']
 assert w==[1]*10+[10]
 assert next(x for x in r['snapshots'] if x['name']=='Battery ON attempt 1')['data']['Battery Power']=='NO'
 assert next(x for x in r['snapshots'] if x['name']=='Battery ON attempt 2')['data']['Battery Power']=='YES'
 assert not any(x['result']=='FAIL' for x in r['rows'])
 assert len([x for x in r['snapshots'] if x['name']=='Operator acknowledged'])==6

def test_battery_still_off_after_recheck_blocks_control():
 f=BatteryNotReady();prompts=[]
 r,_,w=run(f,prompt=lambda p:prompts.append(p['button']))
 assert r['overall']=='FAIL' and f.post==0 and w==[1]*20
 assert prompts==['CHECK BATTERY ON','RECHECK BATTERY ON']
 assert any(x['item']=='Battery Power' and x['stage']=='Battery Enable' and x['result']=='FAIL' for x in r['rows'])
 assert not any(x['item']=='Battery safety' for x in r['rows'])
 assert any(x['stage']=='Door Switch' and x['result']=='SKIP' for x in r['rows'])

def test_cancel_at_battery_recheck():
 f=BatteryNotReady()
 def action(p):
  if p['button']=='RECHECK BATTERY ON':raise Abort('Operator stopped')
 r,_,_=run(f,prompt=action)
 assert f.post==0 and r['overall']=='ERROR'
 assert any(x['item']=='Battery safety' for x in r['rows'])
 assert any(x['stage']=='AC Removal' and x['result']=='SKIP' for x in r['rows'])

def test_live_poll_feedback_and_manual_actions():
 f=Fake();events=[];prompts=[]
 def notify(k,v):f.notify(k,v);events.append((k,v))
 r=Engine(f,dict(META),DEFAULTS,lambda _:NET,prompts.append,notify,lambda _:None).run()
 assert r['overall']=='PASS'
 assert [x['button'] for x in prompts]==['CHECK BATTERY ON','CHECK DOOR OPEN','CHECK DOOR CLOSED','CHECK SOLAR REMOVAL','CHECK AC REMOVAL']
 assert any(k=='poll' and 'Battery Power: YES' in v for k,v in events)
 assert any(k=='poll' and 'LID: closed' in v for k,v in events)
 assert any(k=='poll' and 'Adapter Power: NO' in v for k,v in events)
 assert any(k=='stage' and 'waiting 10 s' in v for k,v in events)
