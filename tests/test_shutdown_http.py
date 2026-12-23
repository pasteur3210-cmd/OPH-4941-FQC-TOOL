"""Real HTTP request/response integration. Mock DUT policy is a hypothesis, not firmware proof."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs
from threading import Thread
import base64
import pytest
from core import DEFAULTS, DataError
from engine import Engine
from web_client import WebClient
from test_regression import raw, installed_system_html, SN, MAC, META, NET

@pytest.fixture
def dut():
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def send(self,code,body='',location=None):
   self.send_response(code)
   if location is not None:self.send_header('Location',location)
   self.end_headers();self.wfile.write(body.encode())
  def authenticated(self):
   return self.headers.get('Authorization')=='Basic '+base64.b64encode(b'admin:admin').decode() and 'sessionid=local-session' in self.headers.get('Cookie','')
  def do_GET(self):
   s=self.server;s.gets.append(self.path)
   if self.path=='/home.htm' and not self.headers.get('Authorization'):
    self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="DUT"');self.send_header('Set-Cookie','sessionid=local-session; Path=/');self.end_headers();return
   if not self.authenticated():self.send(401);return
   paths={'/home.htm':'home','/status.htm':raw('system').replace('3872c0112233',SN,1),'/rrph_battery.htm':raw('battery_page'),'/rrph_select.htm':raw('mps_page')}
   # Replace only the literal SN field, not the MAC.
   if self.path=='/status.htm':
    from core import parse_system
    body=installed_system_html()
    import re
    body=re.sub(r'(Serial Number.*?)(3872c0112233)',lambda m:m[1]+SN,body,count=1,flags=re.S)
    assert parse_system(body)['Serial Number']==SN
    if s.posts and s.identity_changed_after_post:body=body.replace(SN,'OTHER0000000001')
    self.send(200,body);return
   if self.path=='/rrph_select_status.htm':
    name='initial' if s.stage==0 else 'enabled' if s.stage==1 else 'shutdown' if s.stage==2 else 'rmdu'
    body=raw(name)
    if s.stage==0:
     a=body.splitlines();a[16:20]=['34','36','34','34'];body='\n'.join(a)
    if s.stage==1:
     s.enabled_reads+=1
     a=body.splitlines()
     # Field observation: all four power status YES, A(1) NO / B(1) YES.
     if s.source=='battery' or (s.source=='switching' and s.enabled_reads%2==0):
      a[4]='NO';a[6]='YES';a[14]='2168';a[15]='46294';a[16:20]=['33','34','32','34']
     if s.ac_removed:s.ac_reads+=1
     if s.ac_removed and s.ac_reads>=2 and s.missing_presence is not None:a[s.missing_presence]='NO'
     body='\n'.join(a)
    if s.solar_removed or s.ac_removed:
     a=body.splitlines()
     if s.solar_removed and not s.solar_stuck:a[2]='NO'
     if s.ac_removed and not s.ac_stuck:a[0]='NO'
     if s.rmdu_lost:a[1]='NO'
     body='\n'.join(a)
    if s.stage==2:
     a=body.splitlines();a[10:14]=['YES','YES','NO','NO'];body='\n'.join(a)
    if s.stage==2 and s.bad_off_source:
     a=body.splitlines();a[4]='NO';a[5]='YES';body='\n'.join(a)
    if s.stage==1 and s.accepted and s.mode=='delayed':
     s.delay_reads+=1
     if s.delay_reads>=2:s.stage=2
    self.send(200,body);return
   if self.path=='/rrph_battery_status.htm':
    if s.posts:s.post_battery_reads+=1;self.send(503);return
    if s.stage>=2:body=raw('battery_off')
    else:
     body=raw('door_closed' if s.door_closed else 'door_open').replace('100%','47%',1)
    self.send(200,body);return
   self.send(200,paths[self.path]) if self.path in paths else self.send(404)
  def do_POST(self):
   s=self.server;s.posts+=1
   body=parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode())
   base='http://127.0.0.1:'+str(s.server_port)
   s.context_ok=self.authenticated() and self.path=='/boafrm/formOPH494xBattery' and self.headers.get('Origin')==base and self.headers.get('Referer')==base+'/rrph_battery.htm' and self.headers.get('Content-Type')=='application/x-www-form-urlencoded' and body=={'submit-url':['/rrph_battery.htm'],'batteryShutdown':['Shutdown'],'csrftoken':['FIXTURE_TOKEN']}
   if s.context_ok:
    s.accepted=True
    if s.mode=='success':s.stage=2
   self.send(302,location=s.redirect)
 s=ThreadingHTTPServer(('127.0.0.1',0),Handler);s.gets=[];s.posts=0;s.post_battery_reads=0;s.stage=0;s.mode='success';s.redirect='/rrph_battery.htm';s.context_ok=False;s.accepted=False;s.door_closed=False;s.delay_reads=0;s.source='adapter';s.enabled_reads=0;s.missing_presence=None;s.bad_off_source=False;s.solar_removed=False;s.ac_removed=False;s.ac_reads=0;s.solar_stuck=False;s.ac_stuck=False;s.rmdu_lost=False;s.lose_at_solar=False;s.identity_changed_after_post=False
 t=Thread(target=s.serve_forever,daemon=True);t.start()
 yield s
 s.shutdown();s.server_close();t.join()

def client(dut):
 c=WebClient('192.168.1.1','admin','admin');c.base='http://127.0.0.1:'+str(dut.server_port);return c

def run_http(dut):
 c=client(dut);waits=[];prompts=[]
 def prompt(p):
  prompts.append(p['button'])
  if p['button']=='CHECK BATTERY ON':dut.stage=1
  elif p['button']=='CHECK DOOR CLOSED':dut.door_closed=True
  elif p['button']=='CHECK SOLAR REMOVAL':
   dut.door_closed=False;dut.solar_removed=True;dut.rmdu_lost=dut.lose_at_solar
  elif p['button']=='CHECK AC REMOVAL':dut.ac_removed=True
 try:return Engine(c,dict(META),DEFAULTS,lambda _:NET,prompt,wait=waits.append,ack=lambda _:True).run(),waits,prompts
 finally:c.close()

@pytest.mark.parametrize('mode,expected',[('success','PASS'),('delayed','PASS'),('ignored','ERROR')])
def test_shutdown_http_end_to_end(dut,mode,expected):
 dut.mode=mode
 r,waits,prompts=run_http(dut)
 assert dut.context_ok and dut.posts==1 and dut.post_battery_reads==0
 assert r['overall']==expected, r['rows'][-6:]
 assert waits[:6]==[3]+[1]*4+[10]
 assert prompts==['CHECK BATTERY ON','CHECK DOOR CLOSED','CHECK SOLAR REMOVAL','CHECK AC REMOVAL']
 assert dut.solar_removed and dut.ac_removed
 assert len(waits)=={'success':6,'delayed':8,'ignored':26}[mode]
 trace=[s['data'] for s in r['snapshots'] if s['name'].startswith('HTTP trace') and s['data'].get('method')=='POST']
 assert len(trace)==1 and trace[0]['http']==302 and trace[0]['redirect']=='Battery page'
 assert not any(x in str(trace) for x in ('local-session','FIXTURE_TOKEN','admin'))
 assert dut.gets.count('/rrph_battery.htm')==5 # mapping, fresh token, redirect reload
 assert next(x for x in r['rows'] if x['item']=='MCU FW')['result']=='RECORD'

def test_original_request_shape_reproduces_302_no_shutdown(dut):
 dut.stage=1;c=client(dut);c.system()
 c.get('/rrph_battery.htm')
 r=c.session.post(c.base+'/boafrm/formOPH494xBattery',data={'submit-url':'/rrph_battery.htm','batteryShutdown':'Shutdown','csrftoken':'FIXTURE_TOKEN'},allow_redirects=False)
 assert r.status_code==302 and not dut.context_ok and c.mps()['Battery Power']=='YES';c.close()

@pytest.mark.parametrize('loc',['/home.htm','http://example.invalid/rrph_battery.htm','/rrph_battery.htm?secret=x',''])
def test_shutdown_redirect_rejected(dut,loc):
 dut.redirect=loc;dut.mode='ignored';r,_,prompts=run_http(dut)
 assert dut.posts==1 and r['overall']=='ERROR' and 'CHECK AC REMOVAL' in prompts
 assert any('Unexpected shutdown redirect' in x['actual'] for x in r['rows'])
 assert not any(x['data'].get('redirect')==loc for x in r['snapshots'])

@pytest.mark.parametrize('source',['battery','switching'])
def test_field_source_switch_does_not_block_post(dut,source,tmp_path):
 dut.source=source
 r,waits,prompts=run_http(dut)
 assert dut.posts==1 and dut.context_ok and r['overall']=='PASS'
 pre=next(s['data'] for s in r['snapshots'] if s['name']=='Shutdown Precheck MPS')
 assert pre['Adapter Power']==pre['Solar Panel Power']=='NO'
 assert pre['RMDU Power']==pre['Battery Power']=='YES'
 if source=='battery':assert pre['Adapter Efuse A(1)']=='NO' and pre['Battery Efuse B(1)']=='YES'
 assert pre['decision']=='allowed' and len([k for k in pre if k.endswith('Power')])==4
 assert waits==[3]+[1]*4+[10] and 'CHECK AC REMOVAL' in prompts
 assert any(x['item']=='Shutdown request' and x['actual']=='POST HTTP 302' for x in r['rows'])
 assert any(x['item']=='Battery OFF verification' and x['result']=='PASS' for x in r['rows'])
 from records import persist
 p=persist(tmp_path,r)
 assert 'Shutdown Precheck MPS' in (p/'debug.log').read_text()

@pytest.mark.parametrize('index,key',[(1,'RMDU Power'),(3,'Battery Power')])
def test_late_missing_presence_blocks_post(dut,index,key):
 dut.source='battery';dut.missing_presence=index
 r,waits,prompts=run_http(dut)
 assert r['overall']=='ERROR' and dut.posts==0 and 10 not in waits
 assert 'CHECK AC REMOVAL' in prompts
 pre=next(s['data'] for s in r['snapshots'] if s['name']=='Shutdown Precheck MPS')
 assert pre[key]=='NO' and pre['decision']=='blocked'
 assert any(x['item']=='Shutdown command' and 'NOT SENT' in x['actual'] and key in x['actual'] for x in r['rows'])

def test_battery_off_efuse_not_a_judgment(dut):
 dut.source='battery';dut.bad_off_source=True
 r,waits,prompts=run_http(dut)
 assert r['overall']=='PASS' and dut.posts==1 and waits==[3]+[1]*4+[10]
 assert any(x['item']=='Battery OFF verification' and x['result']=='PASS' for x in r['rows'])
 assert [x['item'] for x in r['rows'] if x['stage']=='Battery Shutdown' and 'Efuse' in x['item']]==['PSE1 Efuse','PSE2 Efuse','PSE3 Efuse','PSE4 Efuse']

@pytest.mark.parametrize('field,stage',[('solar_stuck','Solar Removal'),('ac_stuck','AC Removal')])
def test_removal_fail_continues(dut,field,stage):
 setattr(dut,field,True)
 r,waits,prompts=run_http(dut)
 assert r['overall']=='FAIL' and dut.posts==1
 assert any(x['stage']==stage and x['actual']=='YES' and x['result']=='FAIL' for x in r['rows'])
 assert any(x['stage']=='Battery Shutdown' and x['item']=='Battery OFF verification' and x['result']=='PASS' for x in r['rows'])
 assert all(x['result']=='PASS' for x in r['rows'] if x['stage']=='Final Identity')
 assert waits==[3]+[1]*3+[10]

def test_rmdu_lost_during_solar_blocks_ac_and_post(dut):
 dut.lose_at_solar=True
 r,waits,prompts=run_http(dut)
 assert r['overall']=='ERROR' and dut.posts==0
 assert 'CHECK SOLAR REMOVAL' in prompts and 'CHECK AC REMOVAL' not in prompts
 assert any(x['stage']=='AC Removal' and x['result']=='SKIP' for x in r['rows'])
 assert any(x['stage']=='Final Identity' and x['result']=='PASS' for x in r['rows'])

def test_final_identity_changed_after_post(dut):
 dut.identity_changed_after_post=True
 r,_,_=run_http(dut)
 assert r['overall']=='FAIL' and dut.posts==1
 assert any(x['stage']=='Final Identity' and x['item']=='Final SN' and x['result']=='FAIL' for x in r['rows'])

def test_battery_active_ignored_shutdown_still_error(dut):
 dut.source='battery';dut.mode='ignored'
 r,waits,prompts=run_http(dut)
 assert dut.posts==1 and dut.context_ok and r['overall']=='ERROR'
 assert 'CHECK AC REMOVAL' in prompts and len(waits)==26
 assert not any(x['item']=='Battery OFF verification' and x['result']=='PASS' for x in r['rows'])
