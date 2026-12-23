"""LTE/SIM judgment, ID preservation, historical reports and safe continuation."""
import copy
import pytest
from openpyxl import load_workbook
from test_regression import Fake, run
from records import persist, rebuild_master, summary_data
from main import flow_state

IMEI='012345678901234'
ICCID='01234567890123456789'

class LTEFake(Fake):
 def __init__(self,fields):
  super().__init__();self.fields=fields
 def system(self):
  d=super().system()
  for k in ('LTE Module (IMEI)','LTE Module (usb0)','SIM ICCID'):
   d.pop(k,None)
  return dict(d,**self.fields)

@pytest.mark.parametrize('fields,lte,sim,expected',[
 ({'LTE Module (IMEI)':IMEI,'SIM ICCID':ICCID,'LTE IPv4 Address':'N/A','GNSS Location':'Not fixed now'},'Detected','Detected','PASS'),
 ({'LTE Module (IMEI)':IMEI,'SIM ICCID':ICCID[:-1]},'Detected','Detected','PASS'),
 ({'LTE Module (IMEI)':'No device','SIM ICCID':'No LTE module'},'Not Detected','Unable to Check','FAIL'),
 ({'LTE Module (IMEI)':IMEI,'SIM ICCID':'No SIM'},'Detected','Not Detected','FAIL'),
 ({'LTE Module (IMEI)':IMEI,'SIM ICCID':''},'Detected','Unknown','FAIL'),
 ({'LTE Module (IMEI)':IMEI},'Detected','Unknown','FAIL'),
 ({'LTE Module (usb0)':'Connected','SIM ICCID':ICCID},'Detected','Detected','PASS'),
 ({'LTE Module (usb0)':'Connected','LTE IPv4 Address':'10.1.2.3','GNSS Location':'Fixed'},'Detected','Unknown','FAIL'),
 ({'LTE Module (IMEI)':'bad','SIM ICCID':ICCID},'Unknown','Unable to Check','FAIL'),
 ({},'Unknown','Unable to Check','FAIL'),
])
def test_lte_sim_judgment(fields,lte,sim,expected):
 r,f,w=run(LTEFake(fields))
 rows=[x for x in r['rows'] if x['stage']=='LTE / SIM']
 assert [(x['actual'],x['result']) for x in rows]==[(v,'PASS' if v=='Detected' else 'FAIL') for v in (lte,sim)]
 assert r['overall']==expected and f.post==1 and w==[3]+[1]*4+[10]
 assert flow_state('LTE / SIM',rows,None,True)[0]==expected
 assert any(x['item']=='Battery OFF verification' and x['result']=='PASS' for x in r['rows'])
 assert all(x['result']=='PASS' for x in r['rows'] if x['stage']=='Final Identity')
 assert len(rows)==2

def test_identifier_workbooks_and_historical_master(tmp_path):
 r,_,_=run(LTEFake({'LTE Module (IMEI)':IMEI,'SIM ICCID':ICCID}))
 old=copy.deepcopy(r);old['version']='1.0.12'
 for x in old['rows']:
  if x['stage']=='LTE / SIM':x.update(result='RECORD',expected='Record only')
 op=persist(tmp_path,old);original=(op/'result.json').read_bytes()
 p=persist(tmp_path,r);rebuild_master(tmp_path)
 assert (op/'result.json').read_bytes()==original
 for file in ('Test_Record_Summary.xlsx','Detail_Check_Info.xlsx'):
  ws=load_workbook(p/file).active
  cells={a.value:b for a,b in list(ws.rows)[1:]}
  for k,v in [('LTE IMEI',IMEI),('SIM ID (ICCID)',ICCID)]:
   assert cells[k].value==v and cells[k].data_type=='s' and cells[k].number_format=='@'
 ws=load_workbook(tmp_path/'FQC_Master_Record.xlsx').active
 header=[c.value for c in ws[1]]
 for row in list(ws.rows)[1:]:
  d=dict(zip(header,row))
  assert d['LTE IMEI'].value==IMEI and d['SIM ID (ICCID)'].value==ICCID
  assert d['SIM ID (ICCID)'].data_type=='s' and d['SIM ID (ICCID)'].number_format=='@'
  assert d['LTE / SIM'].value==('RECORD' if d['Program Version'].value=='1.0.12' else 'PASS')
  assert d['Overall Result'].value=='PASS'

def test_invalid_ids_blank_raw_retained():
 r,_,_=run(LTEFake({'LTE Module (IMEI)':'No device','SIM ICCID':'No LTE module'}))
 d=summary_data(r)
 assert d['LTE IMEI']==d['SIM ID (ICCID)']==''
 assert r['summary']['IMEI']=='No device' and r['summary']['ICCID']=='No LTE module'
