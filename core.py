"""OPH-4941 inspection rules and strict offline parsers."""
import re, json, math, os, ipaddress, tempfile
from pathlib import Path
from decimal import Decimal, InvalidOperation
from bs4 import BeautifulSoup
VERSION='1.0.16'
DEFAULTS=dict(soc_min=40,soc_max=50,soh=100,pack_min=39000,pack_max=54150,cell_min=2500,cell_max=3650,pse_min=30,pse_max=40,shutdown_wait=10,operator_wait=120,check_outage=False,check_rmdu_pse=False,recovery_threshold=40,ping_count=4,recovery_attempts=2)
MPS_IDS='adapter_power_good rmdu_power_good solar_power_good battery_power_good adapter_efuse1 rmdu_efuse1 battery_efuse adapter_efuse2 rmdu_efuse solar_charge_efuse pse1_efuse pse2_efuse pse3_efuse pse4_efuse mppt_current mppt_voltage pse1_power pse2_power pse3_power pse4_power ac_power_detect'.split()
BAT_IDS=['master_lid']+['battery_'+x for x in 'bmsid hwversion swversion cyclecount soc soh packvoltage packcurrent mincellvoltage maxcellvoltage mincelltemperature maxcelltemperature charging_status'.split()]
MPS=['Adapter Power','RMDU Power','Solar Panel Power','Battery Power','Adapter Efuse A(1)','RMDU Efuse R(1)','Battery Efuse B(1)','Adapter Efuse A(2)','RMDU Efuse R(2)','Solar Charge Efuse S(2)','PSE1 Efuse','PSE2 Efuse','PSE3 Efuse','PSE4 Efuse','MPPT Current (mA)','MPPT Voltage (mV)','PSE1 Output Power (W)','PSE2 Output Power (W)','PSE3 Output Power (W)','PSE4 Output Power (W)','Adapter Outage Detected']
BAT=['LID','BMSID','HW Version','SW Version','Cycle Count','SOC','SOH','Pack Voltage','Pack Current','Minimum Cell Voltage','Maximum Cell Voltage','Minimum Cell Temperature','Maximum Cell Temperature','Battery Charging Status']
class DataError(ValueError): pass
class Abort(Exception): pass
class HttpReadError(DataError):
 def __init__(self,path,status):
  self.status=status;super().__init__(f"GET {path} HTTP {status} after home login")
class RecoveryBlocked(DataError): pass

def atomic_json(path,data):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 fd,name=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
  os.replace(name,path)
 finally:
  if os.path.exists(name):os.unlink(name)

def validate_settings(s):
 if set(s)!=set(DEFAULTS):raise DataError('Settings keys mismatch')
 for k,v in s.items():
  if isinstance(DEFAULTS[k],bool):
   if type(v)!=bool:raise DataError(k)
  elif type(v) not in (int,float) or not math.isfinite(v):raise DataError(k)
 if not (0<=s['soc_min']<s['soc_max']<=100 and 0<=s['soh']<=100 and 0<s['pack_min']<=s['pack_max'] and 0<s['cell_min']<s['cell_max'] and 0<=s['pse_min']<=s['pse_max']):raise DataError('Invalid limits')
 for k in ('shutdown_wait','operator_wait'):
  if not 1<=s[k]<=600 or int(s[k])!=s[k]:raise DataError(k)
 for k,lo,hi in [('recovery_threshold',10,120),('ping_count',1,4),('recovery_attempts',1,3)]:
  if not lo<=s[k]<=hi or int(s[k])!=s[k]:raise DataError(k)
 return dict(s)

def load_settings(path):
 if not Path(path).exists():return dict(DEFAULTS)
 s=json.loads(Path(path).read_text(encoding='utf-8'))
 # Only migrate known prior schema; never silently replace missing production limits.
 added={'recovery_threshold','ping_count','recovery_attempts'}
 if isinstance(s,dict) and set(s)==set(DEFAULTS)-added:s={**s,**{k:DEFAULTS[k] for k in added}}
 return validate_settings(s)

def valid_sn(s):return bool(re.fullmatch(r'[A-Za-z0-9]{15}',s) and re.search('[A-Za-z]',s) and re.search('[0-9]',s))
def mac(s):
 if not re.fullmatch(r'(?:[0-9a-fA-F]{12}|[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}|[0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})',s):raise DataError('Invalid MAC')
 return re.sub('[:-]','',s).upper()

RANGE_KEYS=('sn_start','sn_end','mac_start','mac_end')
def validate_ranges(meta):
 """Inclusive fixed-width ASCII alphanumeric SN and numeric hexadecimal MAC."""
 r={k:str(meta.get(k,'')).strip() for k in RANGE_KEYS}
 if not any(r.values()) and meta.get('engineering_sample'):return r
 if not all(r.values()):raise DataError('Enter all four SN/MAC range fields in Production Data')
 if not all(valid_sn(r[k]) for k in RANGE_KEYS[:2]):raise DataError('SN range endpoints must be 15 ASCII alphanumeric characters')
 for k in RANGE_KEYS[:2]:r[k]=r[k].upper()
 for k in RANGE_KEYS[2:]:r[k]=mac(r[k])
 if r['sn_start']>r['sn_end'] or int(r['mac_start'],16)>int(r['mac_end'],16):raise DataError('Range start must not exceed end')
 return r

def sn_in_range(sn,r):
 return valid_sn(sn) and r['sn_start']<=sn.upper()<=r['sn_end']
def mac_in_range(value,r):
 return int(r['mac_start'],16)<=int(mac(value),16)<=int(r['mac_end'],16)

def number(s,unit=''):
 m=re.fullmatch(r'([+-]?\d+(?:\.\d+)?)\s*'+re.escape(unit),s.strip())
 if not m:raise DataError('Invalid numeric value / unit')
 return Decimal(m[1])

def verify_mapping(html,ids):
 m=re.search(r'const\s+ids\s*=\s*\[([^\]]+)\]',html,re.S)
 if not m or re.findall(r'"([^"]+)"',m[1])!=['oph4941_'+x for x in ids]:raise DataError('Firmware field order mismatch')

def lines(raw,n):
 # Never remove interior blank lines. Only remove a single terminal newline.
 raw=raw.replace('\r\n','\n').replace('\r','\n')
 if raw.endswith('\n'):raw=raw[:-1]
 a=raw.split('\n')
 if len(a)!=n:raise DataError(f'Expected {n} fields, got {len(a)}')
 out=[]
 for x in a:
  x=x.strip();m=re.fullmatch(r'<font\s+color\s*=\s*["\']?(?:red|blue|black|orange)["\']?\s*>([^<>]*)</font>',x,re.I)
  if m:x=m[1].strip()
  if '<' in x or '>' in x:raise DataError('Unexpected HTML')
  out.append(x)
 return out

def parse_mps(raw):
 v=lines(raw,21)
 for i,x in enumerate(v):
  if i<14 or i==20:
   if x not in ('YES','NO'):raise DataError('Invalid MPS state')
  else:
   if number(x)<0 and i!=14:raise DataError('Negative power/voltage')
 return dict(zip(MPS,v))

def parse_battery(raw):
 v=lines(raw,14)
 if v[0].lower() not in ('opened','closed'):raise DataError('Invalid door status')
 for i,unit in {4:'',5:'%',6:'%',7:'mV',8:'mA',9:'mV',10:'mV',11:'degC',12:'degC'}.items():number(v[i],unit)
 if any(not v[i] for i in (2,3,13)):raise DataError('Missing battery field')
 return dict(zip(BAT,v))

SYMBOLS={'status_uptime':'Uptime','status_version':'Firmware Version','status_build_time':'Build Time','status_attain_ip':'Attain IP Protocol','status_ip':'IP Address','status_subnet_mask':'Subnet Mask','status_default_gw':'Default Gateway','status_dhcp_server':'DHCP Server','status_mac':'MAC Address'}
def parse_system(raw):
 soup=BeautifulSoup(raw,'html.parser'); out={}
 if not soup.title or 'MPS Status' not in soup.title.get_text():raise DataError('Not MPS Status HTML')
 for tr in soup.find_all('tr'):
  cells=tr.find_all('td',recursive=False)
  if len(cells)!=2:continue
  a,b=cells; label=a.get_text(' ',strip=True).rstrip(':'); script=a.find('script')
  if script:
   m=re.search(r'dw\((\w+)\)',script.get_text());label=SYMBOLS.get(m[1],'') if m else ''
  if not label or label.startswith('Activate LTE'):continue
  val=b.get_text(' ',strip=True); js=b.find('script')
  if label=='Attain IP Protocol' and js:val='Fixed IP' if 'dw(fmget_ip)' in js.get_text() else 'UNKNOWN'
  if label=='DHCP Server' and js:
   m=re.search(r'choice\s*=\s*(\d+)',js.get_text());val={'0':'Disabled','1':'Client','2':'Enabled','15':'Auto','19':'Auto'}.get(m[1] if m else '', 'UNKNOWN')
  if label in out:raise DataError('Duplicate system field')
  out[label]=val
  if label=='LTE Module (IMEI)':out['IMEI color']=str(b.find('font',color=True).get('color','')) if b.find('font',color=True) else ''
 for k in ['Firmware Version','MCU FW Version','Serial Number','MAC Address','IP Address']:
  if not out.get(k):raise DataError('Missing '+k)
 # Extract known conditional IPv6 literals without executing scripts.
 for key,sym in [('IPv6 Global','status_ipv6_global_ip'),('IPv6 Link-local','status_ipv6_ll')]:
  m=re.search(re.escape(sym)+r"\+'[^\n]*\n\s*<td[^>]*><font[^>]*>([^<]*)",raw)
  out[key]=m[1].strip() if m else 'UNPARSED'
 m=re.search(r"status_default_gw\+'[^\n]*\n\s*<td[^>]*><font[^>]*>([^<]*)",raw)
 out['IPv6 Gateway']=m[1].strip() if m else 'UNPARSED'
 return out

def lte_states(d):
 x=d.get('LTE Module (IMEI)',d.get('LTE Module (usb0)','')).strip();icc=d.get('SIM ICCID','').strip()
 l='Detected' if x.lower()=='connected' or re.fullmatch(r'\d{15}',x) else 'Not Detected' if x.lower()=='no device' else 'Unknown'
 sim='Detected' if l=='Detected' and re.fullmatch(r'\d{19,20}',icc) else 'Unable to Check' if l!='Detected' else 'Not Detected' if icc.lower() in ('no sim','no sim card','not inserted','sim not inserted') else 'Unknown'
 return l,sim

def overall(rows):
 states={r['result'] for r in rows}
 return 'ERROR' if 'ERROR' in states else 'INCOMPLETE' if 'INCOMPLETE' in states else 'FAIL' if 'FAIL' in states else 'INCOMPLETE' if 'SKIP' in states else 'PASS' if 'PASS' in states else 'INCOMPLETE'

def result_counts(rows):
 return {k:sum(r['result']==k for r in rows) for k in ('PASS','FAIL','SKIP','ERROR','INCOMPLETE','RECORD')}
