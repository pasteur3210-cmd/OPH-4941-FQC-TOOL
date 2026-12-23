"""Separate GUI smoke under Xvfb or a desktop; no physical DUT access."""
import sys,time,tempfile,tkinter as tk
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from main import App
import main
from test_regression import Fake,META,NET
from unittest.mock import patch
from core import DEFAULTS,RANGE_KEYS

def run_gui(expected="PASS",sample=False,stop=False,shot=None,reminder=False,manual=False,recovery=False):
 with tempfile.TemporaryDirectory() as td:
  main.ROOT=Path(td);root=tk.Tk();app=App(root);root.update();root.geometry('800x590');root.update();assert app.start_btn.winfo_ismapped();assert app.stop_btn.winfo_ismapped();assert app.start_btn.winfo_rooty()+app.start_btn.winfo_height()<=root.winfo_rooty()+root.winfo_height();root.geometry('1240x800');root.update()
  assert set(app.vars)=={'po','sn','mac','ip','operator','FW','user','password',*RANGE_KEYS};assert app.vars['user'].get()==app.vars['password'].get()=='admin';assert main.PRODUCTION_KEYS==('operator','FW','user','password');assert len(app.entries)==12;assert app.nb.tab(1,'text')=='Production Data';assert app.nb.tab(2,'text')=='Settings';assert app.nb.tab(3,'text')=='Test Records';assert set(app.field_entries)=={'po','sn','mac','ip'};assert app.action_panel.winfo_ismapped();assert float(app.cfgvars['soc_min'].get())==40;app.cfgvars['soc_min'].set('45');app.restore();assert float(app.cfgvars['soc_min'].get())==40
  with patch('main.messagebox.showinfo'):
   app.save_settings();assert app.settings_path.exists()
  for k,v in META.items():
   if k in app.vars:app.vars[k].set(v)
  app.lot_qty.set("100");app.direct.set(True);app.sample.set(sample)
  app.nb.select(app.prod);root.update();app.refresh_lot();root.update()
  if shot:
   import subprocess
   subprocess.run(['import','-window',str(root.winfo_id()),str(Path(shot).with_name('Production_Data.png'))],check=True)
  app.nb.select(app.test);root.update()
  if reminder:app.settings['operator_wait']=1
  f=Fake(change={"battery_on":{"SOC":"99%"}} if expected=="FAIL" else None);f.close=lambda:None
  if recovery:
   from test_v112 import RecoverFake
   class SlowRecovery(RecoverFake):
    def recover_session(self,sn,mm,n,check,progress):
     progress('Ping DUT','RUNNING');time.sleep(.25);check()
     super().recover_session(sn,mm,n,check,progress);time.sleep(.25)
   f=SlowRecovery('401');f.close=lambda:None
  # Delegate stage notification to fake DUT and the real Tk event queue.
  Real=main.Engine
  def new_engine(c,m,s,n,p,notify,wait,stopped,ack,**kwargs):
   def both(k,v):f.notify(k,v);notify(k,v)
   return Real(c,m,s,n,p,both,lambda _:wait(.27 if manual else .15),stopped,ack,**kwargs)
  with patch('main.messagebox.askyesno',return_value=True),patch('main.WebClient',return_value=f),patch('main.ethernet',return_value=NET),patch('main.Engine',side_effect=new_engine):
   app.start();assert app.running;assert str(app.cfgwidgets[0]['state'])=='disabled';deadline=time.monotonic()+12
   seen=[];reminded=False;handled=set();recovery_seen=False;ready_seen=False
   while app.running and time.monotonic()<deadline:
    root.update()
    if app.action_title.get()=='WAITING FOR DUT READY':
     ready_seen=True
     assert app.progress['value']==0 and str(app.cont['state'])=='disabled' and str(app.stop_btn['state'])=='normal'
    if recovery and app.action_title.get()=='AUTO RECOVERY' and not recovery_seen:
     assert str(app.cont['state'])=='disabled' and str(app.stop_btn['state'])=='normal'
     recovery_seen=True
     if shot:
      import subprocess
      subprocess.run(['import','-window',str(root.winfo_id()),str(shot)],check=True)
    if app.prompt_pending and app.prompt_token not in handled:
     button=app.cont.cget('text');token=app.prompt_token
     if reminder and button=='CHECK SOLAR REMOVAL' and not reminded:
      if 'Still waiting' not in app.status.get():
       time.sleep(.03);continue
      assert app.running and str(app.cont['state'])=='normal'
      reminded=True
      if stop:app.stop();continue
     assert app.nb.select()==str(app.test);assert app.action_title.get()=='AUTO DETECTING';assert app.instruction.winfo_ismapped();assert app.cont.winfo_ismapped();assert app.action_text.get();assert str(app.cont['state'])=='normal'
     handled.add(token);seen.append(button)
     if shot and button=='CHECK AC REMOVAL' and expected=='FAIL':
      import subprocess
      subprocess.run(['import','-window',str(root.winfo_id()),str(Path(shot).with_name('AC_Removal.png'))],check=True)
      assert app.action_panel.winfo_width()>=380
      root.geometry('800x590');root.update()
      subprocess.run(['import','-window',str(root.winfo_id()),str(Path(shot).with_name('AC_Removal_Minimum.png'))],check=True)
      assert app.cont.winfo_height()>=app.cont.winfo_reqheight() and app.instruction.winfo_height()>20, (app.cont.winfo_height(),app.cont.winfo_reqheight(),app.instruction.winfo_height())
      assert app.cont.winfo_rooty()+app.cont.winfo_height()<=app.action_panel.winfo_rooty()+app.action_panel.winfo_height()
      assert app.cont.winfo_rootx()+app.cont.winfo_width()<=app.action_panel.winfo_rootx()+app.action_panel.winfo_width()
      assert app.stop_btn.winfo_rooty()+app.stop_btn.winfo_height()<=root.winfo_rooty()+root.winfo_height()
      subprocess.run(['import','-window',str(root.winfo_id()),str(Path(shot).with_name('AC_Removal_Minimum.png'))],check=True)
      root.geometry('1240x800');root.update()
     if stop and not reminder:app.stop()
     else:
      f.action({'button':button})
      if manual:
       app.cont.focus_force();root.update()
       app.cont.event_generate('<KeyPress-Return>');root.update()
       assert app.ack_token==token
       app.cont.event_generate('<KeyPress-Return>');root.update()
       app.cont.event_generate('<KeyRelease-Return>');root.update()
    time.sleep(.03)
   assert ready_seen
   if reminder:assert reminded
   if recovery:assert recovery_seen and f.recovered==1
   root.update();assert not app.running,app.status.get();assert app.result_text.get()==('ERROR' if stop else expected),app.result_text.get()
   report=list((Path(td)/'records').glob('*/result.json'));assert len(report)==1
   import json
   data=json.loads(report[0].read_text());assert data['overall']==('ERROR' if stop else 'INCOMPLETE' if sample else expected)
   assert len(app.flow.get_children())==12;assert 'expected' in app.tree['columns']
   assert 'PASS ' in app.count_text.get() and 'SKIP ' in app.count_text.get()
   if stop:
    assert f.post==0 and app.progress['value']<12 and app.release_text.get().startswith('Release: HOLD')
    assert 'SKIP' in [app.flow.item(x,'values')[2] for x in app.flow.get_children()]
    assert app.battery_text.get()=='Battery: UNVERIFIED'
   else:
    assert f.post==1 and app.progress['value']==12 and app.battery_text.get()=='Battery: OFF VERIFIED'
    assert seen==['CHECK BATTERY ON','CHECK DOOR CLOSED','CHECK SOLAR REMOVAL','CHECK AC REMOVAL']
    completions=[x['data'] for x in data['snapshots'] if x['name']=='Action completion'];assert len(completions)==4
    assert all(x['mode']==('manual' if manual else 'automatic') for x in completions)
    assert app.release_text.get()==('Release: HOLD (Engineering)' if sample else 'Release: '+('PASS' if expected=='PASS' else 'HOLD'))
   if expected=='FAIL' and not stop:assert 'Expected:' in app.action_text.get() and 'Do not release' in app.action_text.get()
   assert str(app.cfgwidgets[0]['state'])=='normal'
   app.show_all();root.update();assert len(app.tree.get_children())==len(data['rows'])
   if not stop:
    app.focus_stage('Battery Inspection');root.update();assert len(app.tree.get_children())==5
   if shot and not recovery:
    import subprocess
    subprocess.run(['import','-window',str(root.winfo_id()),str(shot)],check=True)
  app.close();print(f'GUI smoke {"STOP" if stop else expected+" (engineering)" if sample else expected} scenario PASS: startup, 800x590 controls, Settings save/restore/lock, operator prompts, worker thread, full simulated run, report write, close.')
def run_ready_gui(stop=False):
 from core import DataError
 from engine import Engine
 import json
 with tempfile.TemporaryDirectory() as td:
  main.ROOT=Path(td);root=tk.Tk();app=App(root);root.update()
  for k,v in META.items():
   if k in app.vars:app.vars[k].set(v)
  app.lot_qty.set("100");app.direct.set(True);app.sample.set(False)
  class NotReady(Fake):
   def boot_probe(self,check,progress):check();raise DataError('Web not ready')
   def close(self):pass
  f=NotReady()
  def new_engine(c,m,s,n,p,notify,wait,stopped,ack,**kwargs):
   return Engine(c,m,s,n,p,notify,lambda _:wait(.12),stopped,ack,**kwargs)
  with patch('main.messagebox.askyesno',return_value=True),patch('main.WebClient',return_value=f),patch('main.ethernet',return_value=NET),patch('main.Engine',side_effect=new_engine):
   app.start();deadline=time.monotonic()+12;seen=False
   while app.running and time.monotonic()<deadline:
    root.update()
    if app.action_title.get()=='WAITING FOR DUT READY' and not seen:
     seen=True;assert app.progress['value']==0 and str(app.cont['state'])=='disabled'
     if stop:app.stop()
    time.sleep(.03)
   root.update();assert seen and not app.running
   data=json.loads(next((Path(td)/'records').glob('*/result.json')).read_text())
   assert data['overall']==('INCOMPLETE' if stop else 'ERROR')
   assert f.post==0 and f.system_calls==0 and app.progress['value']==0
   assert app.release_text.get()=='Release: HOLD'
   assert all(app.flow.item(i,'values')[2]=='SKIP' for i in app.flow.get_children())
  app.close();print('GUI DUT Ready '+('STOP' if stop else 'TIMEOUT')+' scenario PASS')
if __name__=='__main__':
 run_gui(shot=sys.argv[1] if len(sys.argv)>1 else None);run_gui('FAIL',sample=True,shot=sys.argv[2] if len(sys.argv)>2 else None);run_gui(stop=True);run_gui('FAIL',reminder=True);run_gui(stop=True,reminder=True);run_gui(manual=True);run_gui(recovery=True,shot=sys.argv[3] if len(sys.argv)>3 else None);run_ready_gui();run_ready_gui(stop=True)
