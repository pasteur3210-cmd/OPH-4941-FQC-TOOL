import pytest
from core import *
from engine import Engine
from test_regression import Fake,META,NET,run,bt
from records import persist
from main import read_production_txt
from openpyxl import load_workbook

def mk(f,meta=None,action=None,ack=lambda _:False,notify=None,wait=lambda _:None,stopped=lambda:False,settings=None):
 return Engine(f,dict(META,**(meta or {})),settings or DEFAULTS,lambda _:NET,action or f.action,notify or f.notify,wait,stopped,ack)
@pytest.mark.parametrize('change,ok',[({'sn_start':'OPH494100000001','sn_end':'OPH494100000001'},True),({'sn_start':'OPH494100000002'},False),({'sn_end':'OPH494100000000'},False),({'mac_start':'38:72:c0:11:22:33','mac_end':'3872c0112233'},True),({'mac_start':'3872C0112234'},False),({'mac_end':'3872C0112232'},False)])
def test_ranges_engine(change,ok):
 f=Fake();r=mk(f,change).run()
 assert r['overall']==('PASS' if ok else 'FAIL')
 assert f.post==int(ok)
 assert any(x['item'] in ('SN range','MAC range') and x['result']==('PASS' if ok else 'FAIL') for x in r['rows'])
@pytest.mark.parametrize('change',[dict(sn_start=''),dict(mac_start='ZZZZZZZZZZZZ'),dict(sn_start='OPH494199999999',sn_end='OPH494100000000'),dict(mac_start='3872C01122FF',mac_end='3872C0112200'),dict(sn_start='TOOSHORT')])
def test_invalid_ranges(change):
 f=Fake();r=mk(f,change).run()
 assert r['overall']=='ERROR' and f.post==0 and f.system_calls==0
def test_engineering_no_ranges_and_no_release():
 f=Fake();r=mk(f,dict(dict.fromkeys(RANGE_KEYS,''),engineering_sample=True)).run()
 assert r['overall']=='INCOMPLETE' and f.post==1
 assert all(x['result']=='RECORD' for x in r['rows'] if x['item'] in ('SN range','MAC range'))
def test_range_reports(tmp_path):
 f=Fake();r=mk(f).run();p=persist(tmp_path,r)
 for file in ['Test_Record_Summary.xlsx','Detail_Check_Info.xlsx']:
  d=dict(list(load_workbook(p/file).active.values)[1:]);assert d['SN Start']==META['sn_start'] and d['MAC End']==META['mac_end']
 w=load_workbook(tmp_path/'FQC_Master_Record.xlsx').active;d=dict(zip(*list(w.values)));assert d['SN Start']==META['sn_start']
@pytest.mark.parametrize('value,out',[('94%', 'FAIL'),('95%','PASS'),('96%','PASS'),('100%','PASS'),('101%','FAIL')])
def test_soh_min(value,out):
 e=mk(Fake(),settings=dict(DEFAULTS,soh=95));b=bt('door_closed');b['SOH']=value;e.battery_rules(b)
 assert next(x['result'] for x in e.rows if x['item']=='SOH')==out
@pytest.mark.parametrize('port,value',[('PSE1 Efuse','NO'),('PSE2 Efuse','NO'),('PSE3 Efuse','YES'),('PSE4 Efuse','YES')])
def test_rmdu_pse_fail(port,value):
 f=Fake(change={'shutdown':{port:value}});r=mk(f).run()
 assert r['overall']=='FAIL' and f.post==1
 assert next(x for x in r['rows'] if x['stage']=='Battery Shutdown' and x['item']==port)['result']=='FAIL'
 assert next(x for x in r['rows'] if x['item']=='Final MAC')['result']=='PASS'
def test_stable_transition_and_reminder():
 f=Fake();samples=iter(['NO','YES','NO','YES','YES']);waits=[];events=[]
 e=mk(f,action=lambda p:None,notify=lambda k,v:events.append((k,v)),wait=waits.append,settings=dict(DEFAULTS,operator_wait=1))
 d,ok=e.action('action','CHECK',lambda:{'Battery Power':next(samples)},'Battery Power','YES','NO')
 assert ok and waits==[1]*4 and d['Battery Power']=='YES'
 assert any(k=='reminder' for k,v in events)
 assert len([x for x in e.snapshots if x['name']=='Operator acknowledged'])==0

def test_already_target_manual_cannot_pass():
 e=mk(Fake(),action=lambda p:None,ack=lambda _:True)
 d,ok=e.action('action','CHECK',lambda:{'LID':'closed'},'LID','closed','closed')
 assert not ok
 assert e.action_result('Door closed',d,ok,'closed','LID')=='FAIL'
def test_unknown_baseline_needs_transition():
 seq=iter(['closed','opened','closed','closed']);e=mk(Fake(),action=lambda p:None)
 d,ok=e.action('action','CHECK',lambda:{'LID':next(seq)},'LID','closed',None);assert ok
def test_read_errors_never_pass_and_end_event():
 e=mk(Fake(),action=lambda p:None,ack=lambda _:True)
 def fail():raise DataError('read unavailable')
 with pytest.raises(DataError):e.action('action','CHECK',fail,'LID','closed','opened')
 assert len([x for x in e.snapshots if x['name']=='Action read error'])==3
def test_early_solar_is_fail_without_prompt_and_safe_shutdown():
 class Early(Fake):
  def mps(self):
   d=super().mps()
   if self.stage==2 and self.door_closed:d['Solar Panel Power']='NO'
   if self.stage==5:d['Solar Panel Power']='NO'
   return d
 f=Early();r=mk(f).run()
 assert r['overall']=='FAIL' and f.post==1
 assert not any(x['name']=='Operator instruction' and x['stage']=='Solar Removal' for x in r['snapshots'])
def test_door_open_fail_still_checks_closed():
 f=Fake();f.door_closed=True
 r=mk(f,ack=lambda _:True).run()
 assert r['overall']=='FAIL' and f.post==1
 assert [x['result'] for x in r['rows'] if x['stage']=='Door Switch']==['FAIL','FAIL','PASS']
def test_range_import_complete_and_invalid(tmp_path):
 p=tmp_path/'p.txt';base='[GENERAL]\nMODEL=OPH-4941\nCUSTOMER_PO=P\n[DEVICE]\nDUT_IP=192.168.1.1\nAPPROVED_FW=F\n[RANGE]\n'
 p.write_text(base+'\n'.join(k+'='+META[k] for k in RANGE_KEYS));assert read_production_txt(p)['mac_start']==META['mac_start']
 p.write_text(base+'SN_START='+META['sn_start'])
 with pytest.raises(DataError):read_production_txt(p)
