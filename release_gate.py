from pathlib import Path
import sys
# Validate with the actual GitHub Actions target, not a newer interpreter.
if sys.version_info[:2] != (3,11):
 raise SystemExit('Release Gate requires Python 3.11 (same as build-windows.yml).')
from core import VERSION
p=Path(__file__).resolve().parent
for f in ['main.py','lot_tracking.py','CT_White.ico','tests/test_v116.py','tests/test_v117.py','tests/gui_lot_smoke.py','engine.py','core.py','records.py','web_client.py','gui_diagnostics.py','requirements.txt','OPH4941_FQC.spec','.github/workflows/build-windows.yml','tests/test_regression.py','tests/test_login.py','tests/test_shutdown_http.py','tests/test_continue_flow.py','tests/test_dashboard.py','tests/test_production_data.py','tests/test_v110.py','tests/test_v111.py','tests/test_v112.py','tests/test_v113.py','tests/test_v114.py','tests/test_v115.py','OPH4941_Production_Data_TEMPLATE.txt']:
 assert (p/f).is_file(),f
for f in ['OPH4941_FQC.spec','.github/workflows/build-windows.yml','README.md','gui_diagnostics.py']:
 assert VERSION in (p/f).read_text(),f
assert len(list((p/'tests/fixtures').glob('*.txt')))==11
assert 'CT_White.ico' in (p/'OPH4941_FQC.spec').read_text()
for source in sorted(p.rglob('*')):
 if source.suffix in ('.py','.spec') and not any(part in ('__pycache__','.pytest_cache','.venv','venv','build','dist','records') for part in source.relative_to(p).parts):
  compile(source.read_bytes(),str(source.relative_to(p)),'exec')
print(f'Python {sys.version.split()[0]}: all project Python/test/spec syntax PASS')
print('Release structure and version alignment: PASS')
