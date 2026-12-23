import pytest
from test_regression import Fake,run,NET,META
from core import DEFAULTS,DataError,overall,result_counts
from engine import Engine
from records import persist
from openpyxl import load_workbook
class BMS(Fake):
 def __init__(self,delay,errors=False):super().__init__();self.delay=delay;self.errors=errors;self.inspection=False;self.reads=0
 def notify(self,k,v):
  super().notify(k,v)
  if k=='stage' and v=='AC Removal':self.inspection=True
 def battery(self):
  assert not self.post
  d=super().battery()
  if self.inspection:
   self.reads+=1
   if self.reads<=self.delay:
    if self.errors:raise DataError('Unavailable')
    d['BMSID']=''
  return d
@pytest.mark.parametrize('errors',[False,True])
def test_late_bmsid(errors):
 f=BMS(10,errors);r,_,w=run(f)
 assert next(x['stage'] for x in r['rows'] if x['item']=='BMSID data availability')=='AC Removal'
 assert r['overall']=='PASS' and f.reads==11 and w==[3]+[1]*4+[2]*10+[10] and f.post==1
@pytest.mark.parametrize('errors',[False,True])
def test_bms_timeout_continues(errors):
 f=BMS(99,errors);r,_,w=run(f)
 assert r['overall']=='FAIL' and f.reads==16 and w==[3]+[1]*4+[2]*15+[10] and f.post==1
 assert any(x['stage']=='AC Removal' and x['result']=='PASS' for x in r['rows'])
 assert next(x['result'] for x in r['rows'] if x['item']=='SOC')=='PASS'
def test_multiple_fail_still_completes(tmp_path):
 f=Fake(actual=True,change={'battery_on':{'LID':'OPENED'}})
 r,_,_=run(f)
 assert r['overall']=='FAIL' and f.post==1
 assert {'PSE Output','Door Switch','Battery Inspection'} <= {x['stage'] for x in r['rows'] if x['result']=='FAIL'}
 assert any(x['stage']=='Final Identity' and x['result']=='PASS' for x in r['rows'])
 p=persist(tmp_path,r);d=dict(load_workbook(p/'Test_Record_Summary.xlsx').active.values)
 assert d['Overall Result']=='FAIL'
 assert 'SOC' in str(d)
 assert result_counts(r['rows'])['FAIL']>=3
def test_initial_missing_supply_skips_dependent_tests():
 f=Fake(change={'initial':{'Solar Panel Power':'NO'}});prompts=[]
 r,_,_=run(f,prompt=lambda p:prompts.append(p))
 assert f.post==0 and not prompts and r['overall']=='FAIL'
 assert {'Battery Enable','Door Switch','Battery Inspection','Battery Shutdown','Solar Removal','AC Removal'} <= {x['stage'] for x in r['rows'] if x['result']=='SKIP'}
 assert any(x['stage']=='PSE Output' and x['result']=='PASS' for x in r['rows'])
 assert any(x['stage']=='Final Identity' for x in r['rows'])
def test_speed_fail_continues():
 f=Fake();r=Engine(f,dict(META),DEFAULTS,lambda _:dict(NET,SpeedBps=10000000),f.action,f.notify,lambda _:None,ack=lambda _:True).run()
 assert r['overall']=='FAIL' and f.post==1
def test_ac_switch_fail_final_read():
 f=Fake(change={'ac_removed':{'Adapter Power':'YES'}})
 r,_,_=run(f)
 assert r['overall']=='FAIL' and f.post==1
 assert any(x['stage']=='Final Identity' and x['result']=='PASS' for x in r['rows'])
def test_skip_cannot_pass():
 assert overall([{'result':'PASS'},{'result':'SKIP'}])=='INCOMPLETE'

def test_12_stage_flow_and_single_target_judgments():
 from engine import STAGE_NAMES
 f=Fake();prompts=[]
 r,_,_=run(f,prompt=lambda p:prompts.append(p['button']))
 assert r['overall']=='PASS'
 assert list(dict.fromkeys(x['stage'] for x in r['rows']))==STAGE_NAMES
 assert STAGE_NAMES[-4:]==['Solar Removal','AC Removal','Battery Shutdown','Final Identity']
 assert [x['item'] for x in r['rows'] if x['stage']=='Solar Removal']==['Solar Panel Power']
 assert [x['item'] for x in r['rows'] if x['stage']=='AC Removal']==['Adapter Power','BMSID data availability']
 assert [x['item'] for x in r['rows'] if x['stage']=='Final Identity']==['Final SN','Final MAC']
 assert prompts[-2:]==['CHECK SOLAR REMOVAL','CHECK AC REMOVAL']
 assert 'SHUTDOWN BATTERY' not in prompts and f.post==1

@pytest.mark.parametrize('stage,change,blocked',[('solar_removed',{'RMDU Power':'NO'},'CHECK SOLAR REMOVAL'),('ac_removed',{'RMDU Power':'NO'},'CHECK AC REMOVAL')])
def test_missing_rmdu_prevents_removal_prompt(stage,change,blocked):
 f=Fake(change={stage:change});prompts=[]
 r,_,_=run(f,prompt=lambda p:prompts.append(p['button']))
 assert blocked in prompts and r['overall']=='ERROR'
 assert any(x['item']=='Removal safety' for x in r['rows'])
 # A later action may proceed only after its own fresh precheck succeeds.
 if stage=='ac_removed':assert f.post==0

def test_master_mixed_versions(tmp_path):
 import copy
 r,_,_=run()
 old=copy.deepcopy(r);old['version']='1.0.5'
 for x in old['rows']:
  if x['stage']=='AC Removal':x['stage']='AC to RMDU'
  if x['stage']=='Final Identity':x['stage']='Final Shipping'
 old['rows']=[x for x in old['rows'] if x['stage']!='Solar Removal']
 persist(tmp_path,old);persist(tmp_path,r)
 ws=load_workbook(tmp_path/'FQC_Master_Record.xlsx').active
 values=list(ws.values);rows={d['Program Version']:d for d in [dict(zip(values[0],row)) for row in values[1:]]}
 assert rows['1.0.5']['AC to RMDU']=='PASS' and rows['1.0.5']['Solar Removal'] is None
 assert rows[r['version']]['Solar Removal']=='PASS' and rows[r['version']]['AC Removal']=='PASS' and rows[r['version']]['Final Identity']=='PASS'
 assert rows[r['version']]['AC to RMDU'] is None


def test_bmsid_blank_early_valid_after_ac_removal(tmp_path):
 class EarlyBlank(Fake):
  def battery(self):
   b=super().battery()
   if self.stage<4:b['BMSID']=''
   return b
 f=EarlyBlank();r,_,w=run(f)
 assert r['overall']=='PASS' and w==[3]+[1]*4+[10] and f.post==1
 assert r['summary']['Battery SN']=='SIB4801526E1400'
 assert not any(x['item']=='BMSID data availability' for x in r['rows'] if x['stage']=='Battery Inspection')
 assert next(x['result'] for x in r['rows'] if x['item']=='BMSID data availability')=='PASS'
