"""Boot-readiness preflight, timeouts, stop, and production compatibility."""
import json
import pytest
from unittest.mock import patch
from types import SimpleNamespace
from requests.exceptions import ConnectionError
from core import DEFAULTS, DataError, Abort
from engine import Engine, STAGE_NAMES
from web_client import WebClient
from records import persist,summary_data
from main import display_results
from test_regression import Fake,META,NET,run,raw,SN,MAC
from test_shutdown_http import dut,client as http_client

class BootFake(Fake):
 def __init__(self,states=(),**kw):
  super().__init__(**kw);self.states=list(states);self.probes=0
 def boot_probe(self,check,progress):
  self.probes+=1;check();progress('Ping DUT','1/1 replies')
  state=self.states.pop(0) if self.states else None
  if isinstance(state,Exception):raise state
  return state if state is not None else super().boot_probe(check,progress)

def exercise(f,network=None,stop=lambda:False,wait_hook=lambda _:None):
 waits=[];events=[];prompts=[]
 def notify(k,v):events.append((k,v));f.notify(k,v)
 def wait(t):waits.append(t);wait_hook(t)
 def prompt(p):prompts.append(p);f.action(p)
 e=Engine(f,dict(META),DEFAULTS,network or (lambda _:NET),prompt,notify,wait,stop,ack=lambda _:True)
 return e.run(),waits,events,prompts

def test_ready_now_no_new_formal_rows_or_columns():
 r,w,events,p=exercise(BootFake())
 assert r['overall']=='PASS' and w==[3]+[1]*4+[10]
 assert list(dict.fromkeys(x['stage'] for x in r['rows']))==STAGE_NAMES
 assert 'DUT Ready' not in summary_data(r)
 assert all(k not in summary_data(r) for k in ('Test ID','MO','BOM','Customer'))
 assert events[0][0]=='ready_start'
 assert next(v for k,v in events if k=='ready_end')['stable_reads']==2
 assert next(i for i,(k,v) in enumerate(events) if k=='ready_end')<next(i for i,(k,v) in enumerate(events) if k=='stage')
 assert len(p)==4

def test_link_down_web_boot_and_retry_then_pass():
 f=BootFake([ConnectionError('secret response'),DataError('Missing Firmware Version'),None,None])
 calls=0
 def network(_):
  nonlocal calls
  calls+=1
  return dict(NET,Status='Disconnected') if calls<=2 else NET
 r,w,ev,p=exercise(f,network)
 assert r['overall']=='PASS' and f.post==1 and len(p)==4
 assert w[:5]==[3]*5 and f.probes==4
 assert 'secret response' not in str(r)
 assert not any(x['result']=='FAIL' for x in r['rows'])

def test_unstable_samples_reset_streak():
 f=BootFake([None,DataError('malformed MPS'),None,{'sn':'OTHER0000000001','mac':MAC},None,None])
 r,w,_,_=exercise(f)
 assert r['overall']=='PASS' and f.probes==6 and w[:5]==[3]*5
 ready=next(s['data'] for s in r['snapshots'] if s['name']=='DUT Ready complete')
 assert ready['attempts']==6 and ready['stable_reads']==2

@pytest.mark.parametrize('failure',['link','web'])
def test_timeout_hold_no_controls_or_product_fail(tmp_path,failure):
 f=BootFake([ConnectionError('no Web')]*50)
 network=(lambda _:dict(NET,Status='Disconnected')) if failure=='link' else (lambda _:NET)
 r,w,ev,p=exercise(f,network);assert sum(w)==120 and len(w)==40
 assert r['overall']=='ERROR' and f.post==0 and f.system_calls==0 and not p
 assert not any(x['result']=='FAIL' for x in r['rows'])
 assert [x['stage'] for x in r['rows'] if x['result']=='SKIP']==STAGE_NAMES
 assert display_results(r['rows'],r['overall'])==('ERROR','HOLD')
 assert next(x for x in r['rows'] if x['item']=='DUT Ready')['result']=='ERROR'
 path=persist(tmp_path,r)
 assert 'DUT Ready end' in (path/'debug.log').read_text()
 assert json.loads((path/'result.json').read_text())['overall']=='ERROR'

def test_stop_during_readiness():
 f=BootFake([DataError('waiting')]);stop=False
 def wait(_):
  nonlocal stop
  stop=True
 r,w,_,p=exercise(f,stop=lambda:stop,wait_hook=wait)
 assert r['overall']=='INCOMPLETE' and f.post==0 and not p and f.system_calls==0
 assert all(x['result'] in ('INCOMPLETE','SKIP') for x in r['rows'])
 assert next(s['data']['status'] for s in r['snapshots'] if s['name']=='DUT Ready end')=='STOPPED'

def test_wrong_identity_not_absorbed_by_readiness():
 f=BootFake(change={'sn':'OTHER0000000001'})
 r,w,_,p=exercise(f)
 assert r['overall']=='ERROR' and f.post==0 and not p and w==[3]
 assert any(x['item']=='SN match' and x['result']=='FAIL' for x in r['rows'])

def test_true_bad_power_remains_formal_fail():
 f=BootFake(change={'initial':{'Solar Panel Power':'NO'}})
 r,_,_,p=exercise(f)
 assert r['overall']=='FAIL' and f.post==0 and not p
 assert any(x['stage']=='Initial Power' and x['item']=='Solar Panel Power' and x['result']=='FAIL' for x in r['rows'])

def test_ping_success_not_enough_real_http(dut):
 c=http_client(dut);old=c.session
 try:
  with patch('web_client.subprocess.run',return_value=SimpleNamespace(stdout=b'Reply TTL=64',returncode=0)),patch.object(c,'mps',side_effect=DataError('Invalid MPS state')):
   with pytest.raises(DataError,match='Invalid MPS'):c.boot_probe(lambda:120,lambda *a:None)
  assert dut.posts==0 and c.session is not old
  assert c._boot_guard is None
 finally:c.close()

def test_read_only_real_http_ping_loss_valid_data(dut):
 c=http_client(dut);events=[]
 try:
  with patch('web_client.subprocess.run',return_value=SimpleNamespace(stdout=b'Destination host unreachable.',returncode=0)):
   d=c.boot_probe(lambda:120,lambda *a:events.append(a))
  assert d=={'sn':SN,'mac':MAC} and dut.posts==0
  assert ('Ping DUT','0/1 replies') in events
  assert dut.gets==['/home.htm','/home.htm','/status.htm','/rrph_select.htm','/rrph_battery.htm','/rrph_select_status.htm']
  assert c._boot_guard is None
 finally:c.close()

def test_stop_before_web_no_requests(dut):
 c=http_client(dut)
 try:
  with pytest.raises(Abort):c.boot_probe(lambda:(_ for _ in ()).throw(Abort()),lambda *a:None)
  assert not dut.gets and not dut.posts
 finally:c.close()
