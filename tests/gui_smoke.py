"""Separate GUI smoke under Xvfb or a desktop; no physical DUT access."""
import sys,time,tempfile,tkinter as tk
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from main import App
import main
from test_regression import Fake,META,NET
from unittest.mock import patch
from core import DEFAULTS

def run_gui(expected="PASS"):
 with tempfile.TemporaryDirectory() as td:
  main.ROOT=Path(td);root=tk.Tk();app=App(root);root.update();root.geometry('800x590');root.update();assert app.start_btn.winfo_ismapped();assert app.stop_btn.winfo_ismapped();assert app.start_btn.winfo_rooty()+app.start_btn.winfo_height()<=root.winfo_rooty()+root.winfo_height();root.geometry('1060x720');root.update()
  assert set(app.vars)=={'po','sn','mac','ip','operator','FW','user','password'};assert app.vars['user'].get()==app.vars['password'].get()=='admin';assert main.PRODUCTION_KEYS==('operator','FW','user','password');assert len(app.entries)==8;assert app.nb.tab(1,'text')=='Production Data';assert app.nb.tab(2,'text')=='Settings';assert app.nb.tab(3,'text')=='Test Records';assert set(app.field_entries)=={'po','sn','mac','ip'};assert app.action_panel.winfo_ismapped();app.cfgvars['soc_min'].set('40');app.restore();assert float(app.cfgvars['soc_min'].get())==45
  with patch('main.messagebox.showinfo'):
   app.save_settings();assert app.settings_path.exists()
  for k,v in META.items():
   if k in app.vars:app.vars[k].set(v)
  app.direct.set(True)
  f=Fake(actual=expected=="FAIL");f.close=lambda:None
  # Delegate stage notification to fake DUT and the real Tk event queue.
  Real=main.Engine
  def new_engine(c,m,s,n,p,notify,wait,stopped):
   def both(k,v):f.notify(k,v);notify(k,v)
   return Real(c,m,s,n,p,both,lambda _:None,stopped)
  with patch('main.WebClient',return_value=f),patch('main.ethernet',return_value=NET),patch('main.Engine',side_effect=new_engine):
   app.start();assert app.running;assert str(app.cfgwidgets[0]['state'])=='disabled';deadline=time.monotonic()+12
   seen=[]
   while app.running and time.monotonic()<deadline:
    root.update()
    if app.prompt_pending:
     assert app.nb.select()==str(app.test);assert app.action_title.get()=='OPERATOR ACTION REQUIRED';assert app.instruction.winfo_ismapped();assert app.cont.winfo_ismapped();assert app.action_text.get();assert str(app.cont['state'])=='normal';seen.append(app.cont.cget('text'));app.continue_test()
    time.sleep(.03)
   root.update();assert not app.running,app.status.get();assert app.status.get().startswith(expected),app.status.get();assert f.post==1;assert len(list((Path(td)/'records').glob('*/Test_Record_Summary.xlsx')))==1
   assert 'FAIL:' in app.status.get() and 'SKIP:' in app.status.get()
   assert 'expected' in app.tree['columns']
   if expected=='FAIL':assert 'Expected:' in app.action_text.get() and 'Do not release' in app.action_text.get()
   assert seen==['CHECK BATTERY ON','CHECK DOOR OPEN','CHECK DOOR CLOSED','CHECK SOLAR REMOVAL','CHECK AC REMOVAL'];assert str(app.cfgwidgets[0]['state'])=='normal'
  app.close();print(f'GUI smoke {expected} scenario PASS: startup, 800x590 controls, Settings save/restore/lock, operator prompts, worker thread, full simulated run, report write, close.')
if __name__=='__main__':run_gui();run_gui('FAIL')
