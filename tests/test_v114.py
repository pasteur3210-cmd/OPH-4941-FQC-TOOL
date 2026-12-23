"""Field-specific missing-SIM text regression; preserve release and reports."""
import pytest
from core import lte_states, parse_system
from records import persist, rebuild_master
from openpyxl import load_workbook
from main import flow_state
from test_regression import run, installed_system_html
from test_v113 import LTEFake, IMEI, ICCID

@pytest.mark.parametrize('message', ['SIM not inserted','sim not inserted','  SIM NOT INSERTED  '])
def test_field_absence_text(message):
 assert lte_states({'LTE Module (IMEI)':IMEI,'SIM ICCID':message})==('Detected','Not Detected')

def test_field_absence_html():
 d=parse_system(installed_system_html().replace('01234567890123456789','SIM not inserted'))
 assert d['SIM ICCID']=='SIM not inserted'
 assert lte_states(d)==('Detected','Not Detected')

def test_no_module_still_unable_to_check():
 assert lte_states({'LTE Module (IMEI)':'No device','SIM ICCID':'SIM not inserted'})==('Not Detected','Unable to Check')

def test_unrecognized_and_blank_are_still_unknown():
 for msg in ('','UNKNOWN','SIM status unavailable','SIM not inserted?'):
  assert lte_states({'LTE Module (IMEI)':IMEI,'SIM ICCID':msg})==('Detected','Unknown')

def test_full_missing_sim_flow_and_excel(tmp_path):
 r,f,w=run(LTEFake({'LTE Module (IMEI)':IMEI,'SIM ICCID':'SIM not inserted','LTE IPv4 Address':'N/A','GNSS Location':'Not fixed now'}))
 rows=[x for x in r['rows'] if x['stage']=='LTE / SIM']
 assert [(x['actual'],x['result']) for x in rows]==[('Detected','PASS'),('Not Detected','FAIL')]
 assert flow_state('LTE / SIM',rows,None,True)==('FAIL','SIM Card: Not Detected')
 assert r['overall']=='FAIL' and f.post==1 and w==[3]+[1]*4+[10]
 assert any(x['item']=='Battery OFF verification' and x['result']=='PASS' for x in r['rows'])
 assert all(x['result']=='PASS' for x in r['rows'] if x['stage']=='Final Identity')
 assert not any(x['result'] in ('ERROR','SKIP','INCOMPLETE') for x in r['rows'])
 assert r['summary']['ICCID']=='SIM not inserted'
 p=persist(tmp_path,r)
 for file in ('Test_Record_Summary.xlsx','Detail_Check_Info.xlsx'):
  d=dict(list(load_workbook(p/file).active.values)[1:])
  assert d['SIM Card']=='Not Detected' and d['SIM ID (ICCID)'] is None and d['LTE IMEI']==IMEI
  assert d['LTE / SIM']=='FAIL'
 ws=load_workbook(tmp_path/'FQC_Master_Record.xlsx').active
 d=dict(zip(list(ws.values)[0],list(ws.values)[1]))
 assert d['SIM Card']=='Not Detected' and d['SIM ID (ICCID)'] is None and d['Overall Result']=='FAIL'
