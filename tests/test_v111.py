import copy,json
from pathlib import Path
from openpyxl import load_workbook
from core import DEFAULTS,VERSION
from engine import Engine
from records import persist,rebuild_master,summary_data
from main import flow_state
from test_regression import Fake,run,META

def sheet_dict(path):
 return dict(list(load_workbook(path).active.values)[1:])

def test_clean_reports_and_timing(tmp_path):
 r,_,_=run();r['meta'].update(mo='OLD',bom='OLD',customer='OLD')
 p=persist(tmp_path,r)
 for file in ['Test_Record_Summary.xlsx','Detail_Check_Info.xlsx']:
  d=sheet_dict(p/file)
  assert not {'Test ID','MO','BOM','Customer'} & d.keys()
  assert d['Battery SN (BMSID)']=='SIB4801526E1400'
  assert d['Test Start Time'] and d['Test End Time']
  assert d['Test Duration (sec)']>=0
  assert [d[f'PSE{i} Output Power (W)'] for i in range(1,5)]==[35]*4
  assert isinstance(d['Battery Pack Voltage (mV)'],(float,int))
  assert d['Battery Minimum Cell Voltage (mV)']>2500
  assert d['Battery Maximum Cell Voltage (mV)']<3650
 data=json.loads((p/'result.json').read_text())
 assert data['id']==r['id'] and len(data['id'])==32
 assert 'start_time' in data and 'end_time' in data and data['version']==VERSION

def test_master_migration_and_duplicate_id(tmp_path):
 old,_,_=run()
 old['version']='1.0.10'
 for k in ('start_time','end_time','duration_sec'):old.pop(k)
 p=persist(tmp_path,old)
 saved=(p/'result.json').read_bytes()
 duplicate=tmp_path/'duplicate';duplicate.mkdir();(duplicate/'result.json').write_bytes(saved)
 new,_,_=run();persist(tmp_path,new);rebuild_master(tmp_path)
 assert (p/'result.json').read_bytes()==saved
 ws=load_workbook(tmp_path/'FQC_Master_Record.xlsx').active
 data=list(ws.values);hdr=data[0]
 assert not {'Test ID','MO','BOM','Customer'} & set(hdr)
 assert len(data)==3
 oldrow=next(dict(zip(hdr,x)) for x in data[1:] if x[hdr.index('Program Version')]=='1.0.10')
 assert oldrow['Test Start Time'] is None and oldrow['Test Duration (sec)'] is None
 assert oldrow['Test End Time'] and oldrow['Overall Result']==old['overall']

def test_lte_hardware_judgment_no_network_or_gnss_judgment():
 class LTE(Fake):
  def system(self):
   d=super().system();d.update({'LTE Module (IMEI)':'123456789012345','SIM ICCID':'12345678901234567890','LTE IPv4 Address':'N/A','LTE IPv6 Address':'N/A','GNSS Location':'Not fixed now'});return d
 r,_,_=run(LTE())
 assert r['overall']=='PASS'
 assert [x['result'] for x in r['rows'] if x['stage']=='LTE / SIM']==['PASS','PASS']
 assert r['summary']['LTE Module']==r['summary']['SIM Card']=='Detected'
 assert next(x for x in r['snapshots'] if x['name']=='System')['data']['GNSS Location']=='Not fixed now'

def test_door_release_stuck_is_fail_but_shutdown_preserved():
 class Stuck(Fake):
  def action(self,p):
   super().action(p)
   if p['button']=='CHECK SOLAR REMOVAL':self.door_closed=True
 r,f,_=run(Stuck())
 assert r['overall']=='FAIL' and f.post==1
 assert next(x for x in r['rows'] if x['item']=='Door released')['result']=='FAIL'

def test_shutdown_and_door_ui_labels():
 r,_,_=run()
 for stage,expected in [('Battery Shutdown','Battery Power: OFF / PSE ON/ON/OFF/OFF'),('Door Switch','opened → closed → opened')]:
  assert flow_state(stage,[x for x in r['rows'] if x['stage']==stage],None,True)==('PASS',expected)
