import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from core import DEFAULTS,load_settings,validate_settings,DataError,HttpReadError,RecoveryBlocked,Abort
from engine import Engine
from web_client import WebClient
from test_regression import META,Fake,NET,raw

class RecoverFake(Fake):
 def __init__(self,mode='stale'):
  super().__init__();self.mode=mode;self.recovered=0;self.pending=False;self.reads=0
 def action(self,p):
  if p['button']=='CHECK BATTERY ON':self.pending=True
  else:super().action(p)
 def mps(self):
  if self.pending and self.stage==1:
   self.reads+=1
   if self.mode=='401' and self.reads==2:raise HttpReadError('/rrph_select_status.htm',401)
   if self.mode=='intermittent' and self.reads%2==0:raise DataError('read unavailable')
  return super().mps()
 def recover_session(self,sn,mm,n,check,progress):
  check();self.recovered+=1
  assert sn==META['sn'] and mm==META['mac'] and n==4
  progress('Ping DUT','4/4 replies');progress('Web session','Authenticated')
  if self.mode=='identity':raise RecoveryBlocked('Recovery DUT identity mismatch')
  if self.mode=='login':raise DataError('Login HTTP 401')
  progress('DUT identity','Matched')
  if self.mode in ('stale','401'):self.stage=2

def run(f,stop=lambda:False,notify=lambda *x:None,settings=None,ack=lambda _:False):
 def both(k,v):f.notify(k,v);notify(k,v)
 return Engine(f,dict(META),settings or DEFAULTS,lambda _:NET,f.action,both,lambda _:None,stop,ack).run()

@pytest.mark.parametrize('mode',['stale','401'])
def test_recovery_then_verified_pass(mode):
 f=RecoverFake(mode);r=run(f)
 assert r['overall']=='PASS' and f.recovered==1 and f.post==1
 s=[x for x in r['snapshots'] if x['stage']=='Battery Enable']
 assert any(x['name']=='Recovery start' for x in s)
 assert any(x['name']=='Recovery complete' for x in s)
 assert [x['data']['stable_reads'] for x in s if x['name']=='Action sample' and x['data']['Battery Power']=='YES']==[1,2]
 assert next(x['data']['reason'] for x in s if x['name']=='Recovery start').startswith('HTTP 401' if mode=='401' else 'Battery Power')
 assert next(x for x in r['rows'] if x['item']=='Battery Power' and x['stage']=='Battery Enable')['result']=='PASS'

@pytest.mark.parametrize('mode,attempts',[('never',2),('intermittent',2),('login',2),('identity',1)])
def test_exhaust_or_identity_blocks_all_controls(mode,attempts):
 f=RecoverFake(mode);r=run(f)
 assert r['overall']=='ERROR' and f.recovered==attempts and f.post==0
 assert any(x['item']=='Test completion' and x['result']=='ERROR' for x in r['rows'])
 assert any(x['stage']=='Battery Shutdown' and x['result']=='SKIP' for x in r['rows'])
 assert not any(x['stage']=='Door Switch' and x['result']=='PASS' for x in r['rows'])

def test_stop_during_recovery():
 f=RecoverFake();stopped=False
 def notify(k,v):
  nonlocal stopped
  if k=='recovery_start':stopped=True
 r=run(f,lambda:stopped,notify)
 assert r['overall']=='ERROR' and f.post==0 and f.recovered==0

def test_old_settings_migration(tmp_path):
 old={k:v for k,v in DEFAULTS.items() if k not in ('recovery_threshold','recovery_attempts','ping_count')};old['soc_max']=100
 p=tmp_path/'fqc_settings.json';p.write_text(json.dumps(old))
 s=load_settings(p)
 assert s['soc_max']==100 and s['recovery_threshold']==40 and s['ping_count']==4 and s['recovery_attempts']==2
 assert json.loads(p.read_text())==old
 del old['pack_min'];p.write_text(json.dumps(old))
 with pytest.raises(DataError):load_settings(p)

@pytest.mark.parametrize('k,v',[('recovery_threshold',0),('recovery_threshold',121),('ping_count',5),('ping_count',2.5),('recovery_attempts',0),('recovery_attempts',4)])
def test_recovery_limits(k,v):
 with pytest.raises(DataError):validate_settings(dict(DEFAULTS,**{k:v}))

def test_real_session_reset_identity_before_status_refresh():
 c=WebClient('192.168.1.1','admin','secret');old=c.session;old.cookies.set('sessionid','old')
 events=[]
 with patch('web_client.subprocess.run',return_value=SimpleNamespace(stdout=b'Reply TTL=64\nReply TTL=64',returncode=0)) as ping,patch.object(c,'login'),patch.object(c,'system',return_value={'Serial Number':META['sn'],'MAC Address':META['mac']}),patch.object(c,'get',side_effect=[raw('mps_page'),raw('battery_page')]) as get:
  c.recover_session(META['sn'],META['mac'],4,lambda:None,lambda k,v:events.append((k,v)))
  assert c.session is not old and not list(c.session.cookies)
  assert ping.call_args.args[0]==['ping.exe','-n','4','-w','1000','192.168.1.1']
  assert ('Ping DUT','2/4 replies (exit 0)') in events
  assert [x.args[0] for x in get.call_args_list]==['/rrph_select.htm','/rrph_battery.htm']
  assert 'secret' not in str(events)
 c.close()

def test_real_recovery_wrong_identity_no_page_refresh():
 c=WebClient('192.168.1.1','admin','secret')
 with patch('web_client.subprocess.run',side_effect=OSError),patch.object(c,'login'),patch.object(c,'system',return_value={'Serial Number':'WRONG','MAC Address':META['mac']}),patch.object(c,'get') as get:
  with pytest.raises(RecoveryBlocked):c.recover_session(META['sn'],META['mac'],4,lambda:None,lambda *x:None)
  get.assert_not_called()
 c.close()

def test_ping_loss_is_not_pass_and_web_can_recover():
 c=WebClient('192.168.1.1','admin','secret');events=[]
 with patch('web_client.subprocess.run',return_value=SimpleNamespace(stdout=b'Destination host unreachable.',returncode=0)),patch.object(c,'login'),patch.object(c,'system',return_value={'Serial Number':META['sn'],'MAC Address':META['mac']}),patch.object(c,'get',side_effect=[raw('mps_page'),raw('battery_page')]):
  c.recover_session(META['sn'],META['mac'],4,lambda:None,lambda k,v:events.append((k,v)))
  assert ('Ping DUT','0/4 replies (exit 0)') in events
 c.close()

# Actual local HTTP session/cookie exchange, not a mocked WebClient.login.
from test_shutdown_http import dut,client as http_client

def test_http_401_reconnect_actual_local_server(dut):
 c=http_client(dut);events=[]
 try:
  assert c.system()['Serial Number']==META['sn'];old=c.session
  c.session.cookies.clear()
  with pytest.raises(HttpReadError) as e:c.mps()
  assert e.value.status==401
  with patch('web_client.subprocess.run',return_value=SimpleNamespace(stdout=b'Reply TTL=64',returncode=0)):
   c.recover_session(META['sn'],META['mac'],4,lambda:None,lambda k,v:events.append((k,v)))
  assert c.session is not old and ('DUT identity','Matched') in events
  assert c.mps()['Battery Power']=='NO'
  assert dut.posts==0
 finally:c.close()
