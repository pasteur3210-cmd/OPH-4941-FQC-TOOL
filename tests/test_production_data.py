from pathlib import Path
import pytest
from main import FIELDS, MAIN_KEYS, PRODUCTION_KEYS, read_production_txt
from core import RANGE_KEYS
from test_regression import Fake, run, META
from records import persist

def test_simplified_fields_and_defaults():
 assert set(MAIN_KEYS)=={'po','sn','mac','ip'}
 assert set(PRODUCTION_KEYS)=={'operator','FW','user','password'}
 assert not set(MAIN_KEYS)&set(PRODUCTION_KEYS)
 d={k:v for _,k,v in FIELDS}
 assert d['user']==d['password']=='admin'
 assert set(d)==set(MAIN_KEYS)|set(PRODUCTION_KEYS)|set(RANGE_KEYS)

@pytest.mark.parametrize('legacy',[True,False])
def test_txt_compat(tmp_path,legacy):
 p=tmp_path/'lot.txt'
 p.write_text('[GENERAL]\nMODEL=OPH-4941\nCUSTOMER_PO=PO123\n'+('CUSTOMER=A\nPRODUCTION_MO=M1\nBOM_PN=X\n' if legacy else '')+'[DEVICE]\nDUT_IP=192.168.1.1\nAPPROVED_FW=A1\n'+('APPROVED_MCU_FW=2.17\n' if legacy else ''))
 assert read_production_txt(p)=={'po':'PO123','ip':'192.168.1.1','FW':'A1',**dict.fromkeys(RANGE_KEYS,'')}

def test_record_no_deprecated_input_or_credentials(tmp_path):
 r,_,_=run();assert r['overall']=='PASS';assert set(r['meta'])==set(META)
 p=persist(tmp_path,r);assert '"password"' not in (p/'result.json').read_text()
 assert r['summary']['MCU FW']=='2.17'
