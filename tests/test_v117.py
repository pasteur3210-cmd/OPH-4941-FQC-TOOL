"""Python 3.11 hotfix: preserve read-only boot probe ping evidence."""
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from test_shutdown_http import dut,client as http_client
from test_regression import SN,MAC

@pytest.mark.parametrize('stdout,returncode,expected',[
 (b'Reply from 192.168.1.1: bytes=32 time<1ms TTL=64',0,'1/1 replies'),
 (b'Reply ttl = 128',0,'1/1 replies'),
 ('Reply TTL=64',0,'1/1 replies'),
 (b'Destination host unreachable.',0,'0/1 replies'),
 (b'Request timed out.',1,'0/1 replies'),
])
def test_boot_probe_ping_evidence_unchanged(dut,stdout,returncode,expected):
 c=http_client(dut);events=[]
 try:
  with patch('web_client.subprocess.run',return_value=SimpleNamespace(stdout=stdout,returncode=returncode)):
   assert c.boot_probe(lambda:120,lambda *a:events.append(a))=={'sn':SN,'mac':MAC}
  assert ('Ping DUT',expected) in events
  assert dut.posts==0
  assert c._boot_guard is None
 finally:c.close()
