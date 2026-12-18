from main import flow_state,stage_completed,display_results,battery_display,STAGES
from engine import STAGE_NAMES

def row(stage,item,actual,result):
 return dict(stage=stage,item=item,actual=actual,result=result,expected='expected')

def test_dashboard_stages_aligned():
 assert [s for s,_ in STAGES]==STAGE_NAMES

def test_engineering_sample_fail_separate_from_release():
 rows=[row('Setup','Engineering sample mode','Non-release inspection','INCOMPLETE'),row('Battery Inspection','SOC','99%','FAIL')]
 assert display_results(rows,'INCOMPLETE')==('FAIL','HOLD (Engineering)')
 assert display_results(rows[:1]+[row('Battery Inspection','SOC','47%','PASS')],'INCOMPLETE')==('PASS','HOLD (Engineering)')
 assert display_results(rows[1:],'FAIL')==('FAIL','HOLD')

def test_stage_completion_and_status():
 rows=[row('PSE Output','PSE1','41','FAIL')]
 assert stage_completed(rows)
 assert flow_state('PSE Output',rows,None,True)==('FAIL','PSE1: 41')
 assert not stage_completed([row('AC Removal','Stage not tested','blocked','SKIP')])
 assert flow_state('AC Removal',[],None,True)==('SKIP','Not executed')
 assert flow_state('AC Removal',[],'AC Removal',False)[0]=='RUNNING'
 assert flow_state('AC Removal',[],None,False)[0]=='PENDING'

def test_battery_verified_only_after_readback():
 rows=[row('Initial Power','Battery Power','NO','PASS'),row('Battery Enable','Battery Power','YES','PASS')]
 assert battery_display(rows)=='ON (last read)'
 rows.append(row('Battery Shutdown','Battery OFF verification','NO','PASS'))
 assert battery_display(rows)=='OFF VERIFIED'
 rows.append(row('Safety','Battery safety','Not verified','ERROR'))
 assert battery_display(rows)=='UNVERIFIED'

def test_failure_record_not_release_pass():
 assert display_results([row('Final Identity','Final SN','matched','PASS')],'ERROR')==('ERROR','HOLD')
 assert display_results([], 'ERROR')==('ERROR','HOLD')
