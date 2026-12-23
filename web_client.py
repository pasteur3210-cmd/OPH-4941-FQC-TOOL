"""Allowlisted local DUT reads and one guarded shutdown POST."""
import ipaddress,json,subprocess,datetime as dt,re
import requests
from requests.auth import HTTPBasicAuth
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from core import *

class WebClient:
 def __init__(self,host,user,password):
  ip=ipaddress.IPv4Address(host)
  if not ip.is_private or ip.is_loopback or ip.is_unspecified or ip.is_multicast:raise DataError('Local DUT IPv4 required')
  self.host=str(ip);self.base='http://'+self.host;self.auth=HTTPBasicAuth(user,password);self.login_trace=[];self._new_session()
 def _new_session(self):
  self.session=requests.Session();self.session.trust_env=False;self.session.auth=self.auth;self.logged_in=False
 def _read(self,path,anonymous=False):
  # Explicitly suppress Basic auth for the initial challenge, not subsequent reads.
  kw={'auth':lambda req:req} if anonymous else {}
  timeout=(4,8)
  guard=getattr(self,'_boot_guard',None)
  if guard:
   remaining=guard();timeout=(min(4,remaining/2),min(8,remaining/2))
  r=self.session.get(self.base+path,timeout=timeout,allow_redirects=False,headers={'Cache-Control':'no-cache, no-store, max-age=0','Pragma':'no-cache'},**kw)
  if len(self.login_trace)<100 or (r.status_code!=200 and len(self.login_trace)<500):
   self.login_trace.append({'time':dt.datetime.now().astimezone().isoformat(timespec='seconds'),'path':path,'http':r.status_code,'anonymous':anonymous,'basic_challenge':r.headers.get('WWW-Authenticate','').lower().startswith('basic'),'session_cookie':any(c.name=='sessionid' for c in self.session.cookies)})
  if guard:guard()
  return r
 def login(self):
  if self.logged_in:return
  # Match captured browser sequence: unauthenticated home challenge, then authenticated home.
  r=self._read('/home.htm',anonymous=True)
  if r.status_code==401:
   if not r.headers.get('WWW-Authenticate','').lower().startswith('basic'):raise DataError('Login challenge is not HTTP Basic')
  elif r.status_code not in (200,301,302,303,307,308):raise DataError('Login challenge /home.htm HTTP '+str(r.status_code))
  r=self._read('/home.htm')
  # Only follow known same-DUT homepage redirects; never forward credentials elsewhere.
  if r.status_code in (301,302,303,307,308):
   location=r.headers.get('Location',''); u=urlsplit(location)
   if u.query or u.fragment or (u.netloc and (u.scheme!='http' or u.netloc!=urlsplit(self.base).netloc)) or u.path not in ('/','/home.htm'):raise DataError('Unexpected login redirect')
   r=self._read('/home.htm')
  if r.status_code==401:raise DataError('Login /home.htm HTTP 401; verify credentials or DUT session policy')
  if r.status_code!=200:raise DataError('Login /home.htm HTTP '+str(r.status_code))
  self.logged_in=True
 def get(self,path):
  if path not in ('/home.htm','/status.htm','/rrph_select.htm','/rrph_battery.htm','/rrph_select_status.htm','/rrph_battery_status.htm'):raise DataError('Read path not allowed')
  self.login()
  r=self._read(path)
  if r.status_code!=200:raise HttpReadError(path,r.status_code)
  return r.text
 def system(self):return parse_system(self.get('/status.htm'))
 def check_maps(self):
  verify_mapping(self.get('/rrph_select.htm'),MPS_IDS);verify_mapping(self.get('/rrph_battery.htm'),BAT_IDS)
 def mps(self):return parse_mps(self.get('/rrph_select_status.htm'))
 def battery(self):return parse_battery(self.get('/rrph_battery_status.htm'))
 def boot_probe(self,check,progress):
  # A fresh read-only session per attempt; ping is evidence only (ICMP may be blocked).
  # Never call shutdown, battery activation, or any POST from the readiness probe.
  remaining=check();progress('Ping DUT','Checking')
  try:
   p=subprocess.run(['ping.exe','-n','1','-w','1000',self.host],capture_output=True,
     timeout=min(3,remaining),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   raw=p.stdout.decode('ascii',errors='ignore') if isinstance(p.stdout,bytes) else str(p.stdout)
   # Python 3.11 does not allow backslashes in f-string expressions.
   replies=len(re.findall(r'(?i)TTL\s*=',raw))
   ping=f'{replies}/1 replies'
  except (OSError,subprocess.TimeoutExpired) as e:ping='Unavailable: '+type(e).__name__
  check();progress('Ping DUT',ping)
  self.session.close();self._new_session();self._boot_guard=check
  try:
   progress('Web session','Authenticating')
   self.login();check()
   d=self.system();check()
   # Allow actual identity/firmware mismatch to be judged by the existing System step.
   mm=mac(d['MAC Address'])
   self.check_maps();check()
   self.mps();check()
   return {'sn':d['Serial Number'],'mac':mm}
  finally:self._boot_guard=None
 def recover_session(self,sn,expected_mac,ping_count,check_stop,progress):
  # Read-only recovery. The ping result is evidence, never an acceptance gate.
  check_stop();progress('Ping DUT', 'RUNNING')
  try:
   p=subprocess.run(['ping.exe','-n',str(int(ping_count)),'-w','1000',self.host],
       capture_output=True,timeout=2*int(ping_count)+3,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   # Windows ping can return success for unreachable messages. Count TTL replies.
   raw=p.stdout.decode('ascii',errors='ignore') if isinstance(p.stdout,bytes) else str(p.stdout)
   replies=len(re.findall(r'(?i)\bTTL\s*=',raw))
   ping=f'{replies}/{int(ping_count)} replies (exit {p.returncode})'
  except (OSError,subprocess.TimeoutExpired) as e:ping='Unavailable: '+type(e).__name__
  progress('Ping DUT',ping);check_stop()
  progress('Web session','Reconnecting')
  self.session.close();self._new_session()
  self.login();progress('Web session','Authenticated');check_stop()
  d=self.system();check_stop()
  if d['Serial Number']!=sn or mac(d['MAC Address'])!=mac(expected_mac):
   progress('DUT identity','MISMATCH')
   raise RecoveryBlocked('Recovery DUT identity mismatch; dependent actions blocked')
  progress('DUT identity','Matched')
  # Reopen status pages as the browser does; strict firmware mapping validation.
  verify_mapping(self.get('/rrph_select.htm'),MPS_IDS);check_stop()
  verify_mapping(self.get('/rrph_battery.htm'),BAT_IDS);check_stop()
  progress('Status pages','Refreshed / mapping verified')
 def shutdown(self,sn,expected_mac):
  # RMDU must maintain supply after Battery OFF. Solar and AC may be absent.
  # Source selection is recorded, not a shutdown gate.
  pre={'method':'PRECHECK','path':'/rrph_select_status.htm','decision':'blocked','reason':'Identity or MPS read not completed'}
  self.login_trace.append(pre)
  d=self.system()
  if d['Serial Number']!=sn or mac(d['MAC Address'])!=mac(expected_mac):
   pre['reason']='DUT identity changed';raise DataError('DUT identity changed; shutdown blocked')
  pre['identity']='matched'
  m=self.mps()
  pre.update(m)
  bad=[k for k in ('RMDU Power','Battery Power') if m[k]!='YES']
  if bad:
   pre['reason']='Required YES: '+', '.join(k+'='+m[k] for k in bad)
   raise DataError('Shutdown NOT SENT: '+pre['reason'])
  pre['decision']='allowed';pre['reason']='RMDU and battery present; source selection recorded only'
  html=self.get('/rrph_battery.htm');verify_mapping(html,BAT_IDS)
  form=BeautifulSoup(html,'html.parser').find('form',attrs={'action':'/boafrm/formOPH494xBattery'})
  if not form:raise DataError('Shutdown form missing')
  token=form.find('input',attrs={'name':'csrftoken'}); submit=form.find('input',attrs={'name':'submit-url'}); btn=form.find('input',attrs={'name':'batteryShutdown'})
  if not token or not token.get('value') or not submit or submit.get('value')!='/rrph_battery.htm' or not btn or btn.get('value')!='Shutdown':raise DataError('Shutdown form mismatch')
  # Reproduce a same-origin browser form submission. Requests does not add
  # Origin or Referer automatically; DUT firmware may enforce CSRF context.
  headers={'Origin':self.base,'Referer':self.base+'/rrph_battery.htm',
           'Content-Type':'application/x-www-form-urlencoded','Cache-Control':'no-cache',
           'Accept':'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'}
  event={'method':'POST','path':'/boafrm/formOPH494xBattery','origin_present':True,
         'referer_present':True,'session_cookie':any(c.name=='sessionid' for c in self.session.cookies),
         'csrf_present':True,'http':'no response','redirect':'none'}
  self.login_trace.append(event)
  r=self.session.post(self.base+'/boafrm/formOPH494xBattery',data={'submit-url':'/rrph_battery.htm','batteryShutdown':'Shutdown','csrftoken':token['value']},headers=headers,timeout=(4,8),allow_redirects=False)
  event['http']=r.status_code
  if r.status_code not in (200,302,303):raise DataError('Shutdown HTTP '+str(r.status_code))
  if r.status_code in (302,303):
   # Only the captured same-DUT Battery page is allowed; a redirect is not proof of OFF.
   u=urlsplit(r.headers.get('Location',''))
   if u.query or u.fragment or u.path!='/rrph_battery.htm' or (u.netloc and (u.scheme!='http' or u.netloc!=urlsplit(self.base).netloc)) or (u.scheme and not u.netloc):
    event['redirect']='unexpected';raise DataError('Unexpected shutdown redirect; keep external power connected')
   event['redirect']='Battery page'
   self.get('/rrph_battery.htm')
  return r.status_code
 def close(self):self.session.close()

def net_eval(d):
 if not isinstance(d,dict) or not d.get('InterfaceIndex') or not d.get('IPAddress') or d.get('NextHop')!='0.0.0.0' or (d.get('IfType')!=6 if 'IfType' in d else d.get('MediaType') not in ('802.3','Ethernet','802_3')):raise DataError('DUT on-link physical Ethernet not identified')
 if type(d.get('SpeedBps')) not in (int,float) or not math.isfinite(d['SpeedBps']) or d['SpeedBps']<0:raise DataError('Invalid link speed')
 if 'ReceiveBps' in d and (type(d['ReceiveBps']) not in (int,float) or not math.isfinite(d['ReceiveBps']) or d['ReceiveBps']<0):raise DataError('Invalid receive speed')
 return (d.get('OperationalStatus')==1 if 'OperationalStatus' in d else d.get('Status')=='Up') and d['SpeedBps']==100000000 and d.get('ReceiveBps',d['SpeedBps'])==100000000

def ethernet(host,timeout=25):
 host=str(ipaddress.IPv4Address(host))
 # Use CIM numeric transmit/receive speeds rather than localized display strings.
 script=r'''$ErrorActionPreference='Stop'; $r=@(Find-NetRoute -RemoteIPAddress 'HOST'); $ip=@($r | Where-Object {$_.IPAddress}); $route=@($r | Where-Object {$_.DestinationPrefix}); if($ip.Count -ne 1 -or $route.Count -ne 1 -or $ip[0].InterfaceIndex -ne $route[0].InterfaceIndex){throw 'Ambiguous DUT route'}; $a=@(Get-NetAdapter -Physical | Where-Object {$_.InterfaceIndex -eq $ip[0].InterfaceIndex}); if($a.Count -ne 1){throw 'Physical adapter not found'}; $a=$a[0]; $c=Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetAdapter | Where-Object {$_.InterfaceIndex -eq $a.InterfaceIndex}; if(@($c).Count -ne 1){throw 'CIM adapter not found'}; $speed=$c.TransmitLinkSpeed; if($null -eq $speed){throw 'Speed missing'}; [pscustomobject]@{Name=$a.Name;InterfaceIndex=$a.InterfaceIndex;IPAddress=$ip[0].IPAddress;NextHop=$route[0].NextHop;DestinationPrefix=$route[0].DestinationPrefix;Status=[string]$a.Status;MediaType=[string]$a.MediaType;IfType=[int]$c.InterfaceType;OperationalStatus=[int]$c.InterfaceOperationalStatus;SpeedBps=[long]$speed;ReceiveBps=[long]$c.ReceiveLinkSpeed}|ConvertTo-Json -Compress'''.replace('HOST',host)
 script='[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; '+script
 p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True,timeout=timeout,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 if p.returncode:raise DataError('PowerShell route/adapter query failed')
 d=json.loads(p.stdout);net_eval(d)
 try:
  network=ipaddress.IPv4Network(d['DestinationPrefix'],strict=False)
  if ipaddress.IPv4Address(host) not in network or ipaddress.IPv4Address(d['IPAddress']) not in network or d['IPAddress']==host:raise ValueError()
 except (KeyError,ValueError):raise DataError('DUT route is not on the PC IPv4 subnet')
 return d
