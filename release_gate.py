from pathlib import Path
from core import VERSION
p=Path(__file__).resolve().parent
for f in ['main.py','engine.py','core.py','records.py','web_client.py','gui_diagnostics.py','requirements.txt','OPH4941_FQC.spec','.github/workflows/build-windows.yml','tests/test_regression.py','tests/test_login.py','OPH4941_Production_Data_TEMPLATE.txt']:
 assert (p/f).is_file(),f
for f in ['OPH4941_FQC.spec','.github/workflows/build-windows.yml','README.md','gui_diagnostics.py']:
 assert VERSION in (p/f).read_text(),f
assert len(list((p/'tests/fixtures').glob('*.txt')))==11
print('Release structure and version alignment: PASS')
