"""Real HTTP request/response integration. Mock DUT policy is a hypothesis, not firmware proof."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs
from threading import Thread
import base64
import pytest
from core import DEFAULTS, DataError
from engine import Engine
from web_client import WebClient
from test_regression import raw, SN, MAC, META, NET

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
    body=raw('system')
    import re
    body=re.sub(r'(Serial Number.*?)(3872c0112233)',lambda m:m[1]+SN,body,count=1,flags=re.S)
    assert parse_system(body)['Serial Number']==SN
    self.send(200,body);return
   if self.path=='/rrph_select_status.htm':
    name='initial' if s.stage==0 else 'enabled' if s.stage==1 else 'shutdown' if s.stage==2 else 'rmdu'
    body=raw(name)
    if s.stage==0:
     a=body.splitlines();a[16:20]=['34','36','34','34'];body='\n'.join(a)
    self.send(200,body);return
   if self.path=='/rrph_battery_status.htm':
    if s.stage>=2:body=raw('battery_off')
    else:
     body=raw('door_closed' if s.door_closed else 'door_open').replace('100%','47%',1)
     if s.accepted and s.mode=='delayed':
      s.delay_reads+=1
      if s.delay_reads>=2:s.stage=2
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
 s=ThreadingHTTPServer(('127.0.0.1',0),Handler);s.gets=[];s.posts=0;s.stage=0;s.mode='success';s.redirect='/rrph_battery.htm';s.context_ok=False;s.accepted=False;s.door_closed=False;s.delay_reads=0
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
  elif p['button']=='CHECK RMDU SWITCHING':dut.stage=3
 try:return Engine(c,dict(META),DEFAULTS,lambda _:NET,prompt,wait=waits.append).run(),waits,prompts
 finally:c.close()

@pytest.mark.parametrize('mode,expected',[('success','PASS'),('delayed','PASS'),('ignored','ERROR')])
def test_shutdown_http_end_to_end(dut,mode,expected):
 dut.mode=mode
 r,waits,prompts=run_http(dut)
 assert dut.context_ok and dut.posts==1
 assert r['overall']==expected, r['rows'][-6:]
 assert waits[0]==10
 assert ('CHECK RMDU SWITCHING' in prompts)==(expected=='PASS')
 assert len(waits)=={'success':1,'delayed':3,'ignored':11}[mode]
 trace=[s['data'] for s in r['snapshots'] if s['name'].startswith('HTTP trace') and s['data'].get('method')=='POST']
 assert len(trace)==1 and trace[0]['http']==302 and trace[0]['redirect']=='Battery page'
 assert not any(x in str(trace) for x in ('local-session','FIXTURE_TOKEN','admin'))
 assert dut.gets.count('/rrph_battery.htm')==3 # mapping, fresh token, redirect reload
 assert next(x for x in r['rows'] if x['item']=='MCU FW')['result']=='RECORD'

def test_original_request_shape_reproduces_302_no_shutdown(dut):
 dut.stage=1;c=client(dut);c.system()
 c.get('/rrph_battery.htm')
 r=c.session.post(c.base+'/boafrm/formOPH494xBattery',data={'submit-url':'/rrph_battery.htm','batteryShutdown':'Shutdown','csrftoken':'FIXTURE_TOKEN'},allow_redirects=False)
 assert r.status_code==302 and not dut.context_ok and c.mps()['Battery Power']=='YES';c.close()

@pytest.mark.parametrize('loc',['/home.htm','http://example.invalid/rrph_battery.htm','/rrph_battery.htm?secret=x',''])
def test_shutdown_redirect_rejected(dut,loc):
 dut.redirect=loc;dut.mode='ignored';r,_,prompts=run_http(dut)
 assert dut.posts==1 and r['overall']=='ERROR' and 'CHECK RMDU SWITCHING' not in prompts
 assert any('Unexpected shutdown redirect' in x['actual'] for x in r['rows'])
 assert not any(x['data'].get('redirect')==loc for x in r['snapshots'])
