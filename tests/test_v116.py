import copy
import pytest
from core import DataError,atomic_json
from lot_tracking import *
from records import persist,repair_records
from test_regression import META,run,Fake
from openpyxl import load_workbook

@pytest.mark.parametrize('n,q',[(1,1),(2,2),(8,8),(9,9),(15,15),(16,16),(25,25),(26,26),(31,31),(32,32),(33,32),(50,32),(51,32),(90,32),(91,32),(150,32),(151,32),(280,32),(281,32),(500,32),(501,125),(1200,125),(1201,125),(3200,125),(3201,200),(10000,200),(10001,315),(35000,315),(35001,None)])
def test_company_table_boundaries(n,q):assert standard_quantity(n)==q

@pytest.mark.parametrize('n,o',[('', ''),('0',''),('-1',''),('1.5',''),('A',''),('１',''),(' 1',''),('1','2'),('100','0'),('100','-1'),('100','2.5'),('100',' 2'),('100','1e1'),('100','１'),('35001',''),('1000000000','')])
def test_bad_counts(n,o):
 with pytest.raises(DataError):quantities(n,o)

@pytest.mark.parametrize('n,o,expected', [('100','',(100,32,None,32)),('100','12',(100,32,12,12)),('100','50',(100,32,50,50)),('35001','100',(35001,None,100,100))])
def test_manual(n,o,expected):assert quantities(n,o)==expected

def make(tmp,lot='1',qty='2'):
 p=make_plan(META,lot,'100',qty);ensure_plan(tmp,p);return p
def attempt(p=None,f=None,idx=0):
 r=run(f)[0]
 if p:r['meta']['lot_plan']=p
 if idx:r['meta'].update(sn='OPH49410000000'+str(idx+1),mac='3872C011223'+str(idx+3))
 return r

def test_pass_fail_retest_and_restart(tmp_path):
 p=make(tmp_path)
 persist(tmp_path,attempt(p,Fake(actual=True)))
 persist(tmp_path,attempt(p))
 t=progress(p,history(tmp_path));assert (t['completed'],t['passed'],t['failed'],t['retests'],t['remaining'])==(1,0,1,1,1)
 persist(tmp_path,attempt(p,idx=1))
 t=progress(active_plan(tmp_path),history(tmp_path));assert (t['completed'],t['passed'],t['failed'],t['remaining'],t['status'])==(2,1,1,0,'COMPLETED')
 assert check_start(META,p,history(tmp_path))['result']=='FAIL'
 with pytest.raises(DataError):check_start(dict(META,sn='OPH494100000003',mac='3872C0112235'),p,history(tmp_path))
 w=load_workbook(tmp_path/'FQC_Lot_Summary.xlsx');assert w.sheetnames==['Lots','Units'];assert list(w['Lots'].values)[1][7:14]==(2,1,1,0,1,0,'COMPLETED')
 assert not any('AC/RE' in str(c) or 'Acceptance' in str(c) for row in w['Lots'].values for c in row)
 w=load_workbook(tmp_path/'FQC_Master_Record.xlsx');assert len(list(w.active.values))==4
 assert not {'Test ID','MO','BOM','Customer'}&set(next(w.active.values))

@pytest.mark.parametrize('kind',['error','skip','missingstage','wrongidentity','pending','engineering','stop'])
def test_invalid_excluded(tmp_path,kind):
 p=make(tmp_path);r=attempt(p)
 if kind=='error':r['overall']='ERROR'
 if kind=='skip':r['rows'][0]['result']='SKIP'
 if kind=='missingstage':r['rows']=[x for x in r['rows'] if x['stage']!='Ethernet']
 if kind=='wrongidentity':next(x for x in r['rows'] if x['item']=='Final SN')['result']='FAIL'
 if kind=='engineering':r['meta']['engineering_sample']=True
 if kind=='stop':r['overall']='INCOMPLETE'
 path=persist(tmp_path,r)
 if kind=='pending':r['record_state']='pending';atomic_json(path/'result.json',r)
 assert progress(p,history(tmp_path))['completed']==0

def test_legacy_and_two_lots(tmp_path):
 p=make(tmp_path);persist(tmp_path,attempt());assert progress(p,history(tmp_path))['completed']==0
 persist(tmp_path,attempt(p));q=make(tmp_path,'2')
 assert active_plan(tmp_path)==q and progress(q,history(tmp_path))['completed']==0
 with pytest.raises(DataError):check_start(META,q,history(tmp_path))
 with pytest.raises(DataError):check_start(dict(META,mac='3872C0112235'),q,history(tmp_path))
 with pytest.raises(DataError):check_start(dict(META,sn='OPH494100000002'),q,history(tmp_path))
 assert check_start(dict(META,sn='OPH494100000002',mac='3872C0112234'),q,history(tmp_path)) is None

def test_lock_and_tamper(tmp_path):
 p=make(tmp_path);assert find_plan(tmp_path,' po ',' 1 ')==p
 with pytest.raises(DataError):ensure_plan(tmp_path,make_plan(META,'1','100','3'))
 with pytest.raises(DataError):validate_plan(dict(p,required_sample=99))
 lock=StationLock(tmp_path)
 with pytest.raises(DataError):StationLock(tmp_path)
 lock.close();StationLock(tmp_path).close()

def test_record_error_no_count(tmp_path,monkeypatch):
 import records
 p=make(tmp_path);orig=records.rebuild_lots
 def fail(*_):raise PermissionError('open Excel')
 monkeypatch.setattr(records,'rebuild_lots',fail)
 r=attempt(p);persist(tmp_path,r);assert r['record_state']=='pending' and r['overall']=='ERROR';assert progress(p,history(tmp_path))['completed']==0
 assert load_workbook(tmp_path/'FQC_Master_Record.xlsx').active.max_row==1
 monkeypatch.setattr(records,'rebuild_lots',orig);assert repair_records(tmp_path)==1
 assert progress(p,history(tmp_path))['completed']==0
 assert history(tmp_path)[0]['overall']=='ERROR'

def test_duplicate_record_uuid(tmp_path):
 p=make(tmp_path);r=attempt(p);persist(tmp_path,r);atomic_json(tmp_path/'duplicate'/'result.json',r)
 assert len(history(tmp_path))==1 and progress(p,history(tmp_path))['completed']==1
 atomic_json(tmp_path/'duplicate'/'result.json',dict(r,overall='FAIL'))
 with pytest.raises(DataError):history(tmp_path)
