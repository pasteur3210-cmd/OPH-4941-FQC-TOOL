"""Interactive Tk validation of the new lot layer; no physical DUT."""
import sys,time,tempfile,tkinter as tk
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
import main
from main import App
from lot_tracking import history
from test_regression import META,NET,Fake
from engine import Engine

def pump(root):
 root.update();time.sleep(.15);root.update()

def actual_run(app,root,fail=False):
 f=Fake(change={'battery_on':{'SOC':'99%'}} if fail else None);f.close=lambda:None
 def factory(c,m,s,n,p,notify,wait,stopped,ack,**kw):
  def both(k,v):f.notify(k,v);notify(k,v)
  return Engine(c,m,s,n,p,both,lambda _:wait(.12),stopped,ack,**kw)
 with patch('main.messagebox.askyesno',return_value=True),patch('main.WebClient',return_value=f),patch('main.ethernet',return_value=NET),patch('main.Engine',side_effect=factory):
  app.start();assert app.running
  deadline=time.monotonic()+15;handled=set()
  while app.running and time.monotonic()<deadline:
   root.update()
   if app.prompt_pending and app.prompt_token not in handled:
    handled.add(app.prompt_token);f.action({'button':app.cont.cget('text')})
   time.sleep(.03)
  assert not app.running;assert app.result_text.get()==('FAIL' if fail else 'PASS');assert f.post==1

with tempfile.TemporaryDirectory() as td:
 main.ROOT=Path(td);root=tk.Tk();app=App(root);pump(root)
 assert app.icon_ok
 for frame in (app.prod,app.cfg,app.rec,app.test):
  app.tab_buttons[str(frame)].invoke();pump(root)
  assert app.nb.select()==str(frame)
  assert app.tab_buttons[str(frame)].cget('bg')=='#164a80'
  assert all(b.cget('bg')=='#e1e5ea' for k,b in app.tab_buttons.items() if k!=str(frame))
 for k,v in META.items():
  if k in app.vars:app.vars[k].set(v)
 app.direct.set(True);app.nb.select(app.prod);root.geometry('800x590');pump(root)
 e=app.lot_widgets[1];e.insert(0,'abc');assert app.lot_qty.get()==''
 e.insert(0,'100');assert app.lot_qty.get()=='100'
 e=app.lot_widgets[2];e.insert(0,'1.5');assert app.sample_qty.get()=='';e.insert(0,'1');assert app.sample_qty.get()=='1'
 pump(root);assert 'BELOW STANDARD' in app.plan_text.get()
 assert app.import_btn.winfo_ismapped() and app.import_btn.winfo_rooty()+app.import_btn.winfo_height()<=root.winfo_rooty()+root.winfo_height()
 assert app.prod_canvas.yview()[1]>=0
 root.geometry('1240x800');app.nb.select(app.test);pump(root)
 with patch('main.messagebox.askyesno',return_value=False),patch('main.WebClient') as web:
  app.start();assert not app.running and not web.called
 actual_run(app,root,True);assert 'Completed 1 / 1' in app.lot_counts.get() and 'FAIL 1' in app.lot_counts.get();assert app.lot_extra.get().startswith('COMPLETED')
 assert str(app.lot_widgets[1]['state'])=='readonly'
 with patch('main.messagebox.askyesno',return_value=False),patch('main.WebClient') as web:
  app.start();assert not app.running and not web.called
 actual_run(app,root);assert 'Completed 1 / 1' in app.lot_counts.get() and 'FAIL 1' in app.lot_counts.get() and 'Retest attempts 1' in app.lot_extra.get()
 app.close();root=tk.Tk();app=App(root);pump(root)
 assert app.vars['po'].get()==META['po'] and app.lot_qty.get()=='100' and app.sample_qty.get()=='1'
 assert 'Completed 1 / 1' in app.lot_counts.get() and 'FAIL 1' in app.lot_counts.get()
 app.vars['operator'].set('QA');app.vars['sn'].set('OPH494100000002');app.vars['mac'].set('3872C0112234');app.direct.set(True)
 with patch('main.messagebox.showerror') as err,patch('main.WebClient') as web:
  app.start();assert not app.running and not web.called and 'completed' in str(err.call_args).lower()
 app.lot_id.set('2');pump(root);assert str(app.lot_widgets[1]['state'])=='normal'
 assert 'Completed 0 / 1' in app.lot_counts.get()
 app.close()
print('GUI lot smoke PASS: tabs, icon decode, numeric input, manual warning and cancellation, FAIL/retest/PASS, locked quantity, restart, cap and new lot.')
