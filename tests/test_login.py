"""Real HTTP round trips on local mock server; reproduces session-gated DUT."""
import base64,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import pytest
from web_client import WebClient,DataError
BODY=(Path(__file__).parent/'fixtures/system.txt').read_bytes()
@pytest.fixture
def server():
 class H(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def do_GET(self):
   self.server.calls.append((self.path,bool(self.headers.get('Authorization')),bool(self.headers.get('Cookie'))))
   auth=self.headers.get('Authorization')=='Basic '+base64.b64encode(b'test:secret').decode()
   cookie='sessionid=challenge' in self.headers.get('Cookie','')
   if self.path=='/home.htm' and not self.headers.get('Authorization'):
    self.send_response(401);self.send_header('WWW-Authenticate','Basic realm=""');self.send_header('Set-Cookie','sessionid=challenge; Path=/');self.end_headers();return
   if not auth or not cookie:
    self.send_response(401);self.send_header('WWW-Authenticate','Basic realm=""');self.end_headers();return
   if self.path=='/home.htm' and self.server.redirect:
    self.send_response(302);self.send_header('Location',self.server.redirect);self.end_headers();return
   self.send_response(200);self.end_headers();self.wfile.write(BODY if self.path=='/status.htm' else b'<html>home</html>')
 s=ThreadingHTTPServer(('127.0.0.1',0),H);s.calls=[];s.redirect=None
 t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
 yield s
 s.shutdown();s.server_close();t.join()
def client(s,password='secret'):
 c=WebClient('192.168.1.1','test',password);c.base='http://127.0.0.1:'+str(s.server_port);return c
def test_reproduce_direct_401_then_fix(server):
 c=client(server)
 assert c.session.get(c.base+'/status.htm').status_code==401
 assert c.system()['Serial Number']=='3872c0112233'
 assert server.calls==[('/status.htm',True,False),('/home.htm',False,False),('/home.htm',True,True),('/status.htm',True,True)]
 c.system();assert server.calls[-1]==('/status.htm',True,True);assert len(server.calls)==5
 assert 'secret' not in str(c.login_trace) and 'challenge' not in str([x['session_cookie'] for x in c.login_trace]);c.close()
def test_wrong_password_no_retry(server):
 c=client(server,'wrong')
 with pytest.raises(DataError,match='Login /home.htm HTTP 401'):c.system()
 assert len(server.calls)==2 and not c.logged_in;c.close()
def test_redirect_blocked(server):
 server.redirect='http://example.com/home.htm';c=client(server)
 with pytest.raises(DataError,match='Unexpected login redirect'):c.system()
 assert len(server.calls)==2;c.close()
def test_cookie_lost_after_login(server):
 c=client(server);c.system();c.session.cookies.clear()
 with pytest.raises(DataError,match='after home login'):c.system()
 assert len(server.calls)==4;c.close()

def test_trace_persists_excel(tmp_path):
 from test_regression import Fake,run
 from records import persist
 from openpyxl import load_workbook
 f=Fake();f.login_trace=[dict(path='/home.htm',http=401,anonymous=True,basic_challenge=True,session_cookie=True)]
 r,_,_=run(f);p=persist(tmp_path,r)
 assert r['overall']=='PASS'
 assert 'HTTP trace 1' in str(list(load_workbook(p/'Detail_Check_Info.xlsx')['Web and PC Snapshots'].values))
 assert 'session_cookie' in (p/'debug.log').read_text()
