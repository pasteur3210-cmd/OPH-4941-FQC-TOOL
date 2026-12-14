"""English Windows GUI; all Tk interactions on the UI thread."""
import tkinter as tk
from tkinter import ttk,messagebox,filedialog
import sys,os,threading,queue,time,datetime as dt,configparser
from pathlib import Path
from core import *
from engine import Engine
from web_client import WebClient,ethernet
from records import persist,rebuild_master,repair_records
from gui_diagnostics import GuiDiagnostics
ROOT=Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
APP='OPH-4941 FQC Test Tool V'+VERSION
FIELDS=[('Operator','operator',''),('Customer','customer',''),('PO','po',''),('MO','mo',''),('BOM P/N','bom',''),('DUT IP','ip','192.168.1.1'),('Approved FW','FW',''),('Approved MCU FW','MCU FW',''),('Username','user','admin'),('Password','password',''),('Scan SN (15 chars)','sn',''),('Scan MAC','mac','')]
class App:
 def __init__(self,root):
  self.root=root;root.title(APP);root.geometry('1060x720');root.minsize(800,590)
  self.events=queue.Queue();self.cancel=threading.Event();self.answer=threading.Event();self.running=False;self.prompt_pending=False;self.entries=[];self.settings_path=ROOT/'config/fqc_settings.json';self.settings_error='';self.last_dir=None
  try:self.settings=load_settings(self.settings_path)
  except Exception:self.settings=dict(DEFAULTS);self.settings_error='Settings file invalid. Review and save defaults before testing.'
  self.diag=GuiDiagnostics(ROOT/'records/GUI_Diagnostics');self.diag.start();root.protocol('WM_DELETE_WINDOW',self.close)
  self.nb=ttk.Notebook(root);self.nb.pack(fill='both',expand=True,padx=10,pady=10)
  self.test=ttk.Frame(self.nb,padding=10);self.cfg=ttk.Frame(self.nb,padding=10);self.nb.add(self.test,text='FQC Test');self.nb.add(self.cfg,text='Settings');self.rec=ttk.Frame(self.nb,padding=15);self.nb.add(self.rec,text='Test Records')
  top=ttk.LabelFrame(self.test,text='Production / DUT Information',padding=6);top.pack(fill='x');self.vars={}
  for i,(label,key,default) in enumerate(FIELDS):
   self.vars[key]=tk.StringVar(value=default);cell=ttk.Frame(top);cell.grid(row=i//4,column=i%4,sticky='ew',padx=5,pady=3);top.columnconfigure(i%4,weight=1)
   ttk.Label(cell,text=label).pack(anchor='w');e=ttk.Entry(cell,textvariable=self.vars[key],show='*' if key=='password' else '',width=18);e.pack(fill='x');self.entries.append(e)
  self.entries[-2].bind('<Return>',lambda _:self.entries[-1].focus_set());self.entries[-1].bind('<Return>',lambda _:self.start())
  self.direct=tk.BooleanVar();self.direct_cb=ttk.Checkbutton(self.test,text='PC directly connected to DUT; approved fixture / four loads connected; Battery initially OFF',variable=self.direct);self.direct_cb.pack(anchor='w',pady=4);self.sample=tk.BooleanVar(value=False);self.sample_cb=ttk.Checkbutton(self.test,text='Engineering sample mode (temporary SN allowed; NEVER release PASS)',variable=self.sample);self.sample_cb.pack(anchor='w')
  bar=ttk.Frame(self.test);bar.pack(fill='x',side='bottom',pady=5)
  self.start_btn=ttk.Button(bar,text='START FQC TEST',command=self.start);self.start_btn.pack(side='left');self.cont=ttk.Button(bar,text='Continue',command=self.continue_test,state='disabled');self.cont.pack(side='left',padx=5);self.stop_btn=ttk.Button(bar,text='STOP',command=self.stop,state='disabled');self.stop_btn.pack(side='left');self.open_btn=ttk.Button(bar,text='Open Records',command=self.open_records);self.open_btn.pack(side='right');self.import_btn=ttk.Button(bar,text='Import Production TXT',command=self.import_lot);self.import_btn.pack(side='right',padx=5)
  self.status=tk.StringVar(value=self.settings_error or 'READY FOR TEST');self.banner=tk.Label(self.test,textvariable=self.status,anchor='w',justify='left',wraplength=900,bg='#e6eef8',fg='#193f69',font=('Arial',12,'bold'),padx=9,pady=8);self.banner.pack(fill='x',pady=5);self.banner.bind('<Configure>',lambda e:self.banner.configure(wraplength=max(100,e.width-20)))
  tbl=ttk.Frame(self.test);tbl.pack(fill='both',expand=True)
  self.tree=ttk.Treeview(tbl,columns=('stage','item','actual','result'),show='headings',height=12);self.tree.pack(side='left',fill='both',expand=True);sb=ttk.Scrollbar(tbl,command=self.tree.yview);sb.pack(side='right',fill='y');self.tree.configure(yscrollcommand=sb.set)
  for k,w in [('stage',155),('item',235),('actual',350),('result',100)]:self.tree.heading(k,text=k.title());self.tree.column(k,width=w,minwidth=75)
  for k,c in [('PASS','#17643b'),('FAIL','#b32626'),('ERROR','#b32626'),('INCOMPLETE','#b32626')]:self.tree.tag_configure(k,foreground=c)
  self.cfgvars={};self.cfgwidgets=[]
  labels={'soc_min':'SOC minimum (>= %)', 'soc_max':'SOC maximum (< %)', 'soh':'SOH required (%)','pack_min':'Pack minimum (>= mV)','pack_max':'Pack maximum (<= mV)','cell_min':'Minimum cell (> mV)','cell_max':'Maximum cell (< mV)','pse_min':'PSE minimum (>= W)','pse_max':'PSE maximum (<= W)','shutdown_wait':'Shutdown wait (seconds)','operator_wait':'Operator action timeout (seconds)','check_outage':'Require Adapter Outage status (optional)','check_rmdu_pse':'Require RMDU PSE 1/2 ON, 3/4 OFF (optional)'}
  for i,(k,v) in enumerate(self.settings.items()):
   self.cfgvars[k]=tk.BooleanVar(value=v) if isinstance(v,bool) else tk.StringVar(value=str(v));row=i//2;col=(i%2)*2
   if isinstance(v,bool):w=ttk.Checkbutton(self.cfg,text=labels[k],variable=self.cfgvars[k]);w.grid(row=row,column=col,columnspan=2,sticky='w',pady=8)
   else:
    ttk.Label(self.cfg,text=labels[k]).grid(row=row,column=col,sticky='w',padx=5,pady=8);w=ttk.Entry(self.cfg,textvariable=self.cfgvars[k],width=12);w.grid(row=row,column=col+1,padx=5)
   self.cfgwidgets.append(w)
  self.cfgwidgets.extend([ttk.Button(self.cfg,text='Save Settings',command=self.save_settings),ttk.Button(self.cfg,text='Restore Default',command=self.restore)])
  self.cfgwidgets[-2].grid(row=10,column=0,pady=15);self.cfgwidgets[-1].grid(row=10,column=1,pady=15)
  ttk.Label(self.cfg,text='QA / engineering use only. Confirm approved limits and fixture before production.').grid(row=11,column=0,columnspan=4,sticky='w')
  ttk.Label(self.rec,text='Test Records / Diagnostics',font=('Arial',15,'bold')).pack(anchor='w',pady=8)
  ttk.Label(self.rec,text='Each test: Summary + Detail Excel. Master is rebuilt from completed result.json files.\nClose Excel before repairing records. Recovery preserves ERROR; retest is required.').pack(anchor='w',pady=8)
  ttk.Button(self.rec,text='Open Records Folder',command=self.open_records).pack(anchor='w',pady=5)
  self.repair_btn=ttk.Button(self.rec,text='Repair Records / Rebuild Master',command=self.repair);self.repair_btn.pack(anchor='w',pady=5)
  root.after(100,self.drain)
 def repair(self):
  if self.running:return
  try:
   n=repair_records(ROOT/'records');messagebox.showinfo(APP,f'Recovered {n} pending records; master rebuilt.')
  except Exception:messagebox.showerror(APP,'Record recovery failed. Close Excel and check storage.')
 def restore(self):
  if self.running:return
  for k,v in DEFAULTS.items():self.cfgvars[k].set(v)
 def save_settings(self):
  if self.running:return
  try:
   new=validate_settings({k:v.get() if isinstance(DEFAULTS[k],bool) else float(v.get()) for k,v in self.cfgvars.items()});old=self.settings;atomic_json(self.settings_path,new);self.settings=new;self.settings_error=''
   with (self.settings_path.parent/'settings_change.log').open('a',encoding='utf-8') as f:f.write(json.dumps({'time':dt.datetime.now().isoformat(),'operator':self.vars['operator'].get(),'old':old,'new':new})+'\n')
   messagebox.showinfo(APP,'Settings saved.')
  except Exception:messagebox.showerror(APP,'Invalid settings or file write failure.')
 def import_lot(self):
  if self.running:return
  p=filedialog.askopenfilename(filetypes=[('Production text','*.txt')]);
  if not p:return
  try:
   c=configparser.ConfigParser(interpolation=None);c.read(p,encoding='utf-8-sig');g=c['GENERAL'];d=c['DEVICE'];
   if g['MODEL']!='OPH-4941':raise ValueError()
   data={'customer':g['CUSTOMER'],'po':g['CUSTOMER_PO'],'mo':g['PRODUCTION_MO'],'bom':g['BOM_PN'],'ip':d['DUT_IP'],'FW':d['APPROVED_FW'],'MCU FW':d['APPROVED_MCU_FW']}
   if not all(x.strip() for x in data.values()):raise ValueError()
   ipaddress.IPv4Address(data['ip'])
   for k,v in data.items():self.vars[k].set(v)
  except Exception:messagebox.showerror(APP,'Invalid OPH-4941 production TXT.')
 def start(self):
  if self.running:return
  try:
   if self.settings_error:raise DataError(self.settings_error)
   if not self.direct.get():raise DataError('Confirm direct connection and approved fixture.')
   values={k:v.get().strip() for k,v in self.vars.items()};password=self.vars['password'].get();user=values.pop('user');values.pop('password')
   if not all(values[k] for k in ('operator','po','mo','bom','FW','MCU FW','sn','mac')) or not password or not user:raise DataError('Complete required production, version, label and login fields.')
   values['engineering_sample']=self.sample.get()
   if not valid_sn(values['sn']) and not (values['engineering_sample'] and re.fullmatch(r'[A-Za-z0-9]{1,32}',values['sn'])):raise DataError('SN must be 15 ASCII alphanumeric characters including letters and digits.')
   values['mac']=mac(values['mac']);client=WebClient(values['ip'],user,password)
   # Reject known identity collisions across test history, but allow same SN/MAC retest.
   for p in (ROOT/'records').glob('*/result.json'):
    old=json.loads(p.read_text(encoding='utf-8'))['meta'];a=old['sn']==values['sn'];b=mac(old['mac'])==values['mac']
    if a!=b:raise DataError('Historical SN / MAC collision')
  except Exception as e:messagebox.showerror(APP,str(e) if isinstance(e,DataError) else 'Invalid setup or record history');return
  self.running=True;self.prompt_pending=False;self.cancel.clear();self.answer.clear();self.tree.delete(*self.tree.get_children());self.lock(True);self.status.set('Starting inspection...');self.banner.configure(bg='#e6eef8',fg='#193f69');settings=dict(self.settings)
  def notify(k,v):self.events.put((k,v))
  def prompt(text):
   self.answer.clear();notify('prompt',text)
   if not self.answer.wait(settings['operator_wait']):raise Abort('Operator action timeout')
   if self.cancel.is_set():raise Abort('Operator stopped')
  def wait(seconds):
   if self.cancel.wait(seconds):raise Abort('Operator stopped')
  def worker():
   try:
    r=Engine(client,values,settings,ethernet,prompt,notify,wait,self.cancel.is_set).run();path=persist(ROOT/'records',r);notify('done',(r['overall'],str(path)))
   except Exception as e:notify('done',('ERROR','Record / runtime error: '+type(e).__name__))
   finally:client.close()
  threading.Thread(target=worker,daemon=True).start()
 def lock(self,on):
  for w in self.entries+self.cfgwidgets+[self.direct_cb,self.sample_cb,self.import_btn,self.start_btn,self.repair_btn]:w.configure(state='disabled' if on else 'normal')
  self.stop_btn.configure(state='normal' if on else 'disabled');self.cont.configure(state='disabled')
 def continue_test(self):
  if self.prompt_pending:self.prompt_pending=False;self.cont.configure(state='disabled');self.status.set('Checking DUT...');self.answer.set()
 def stop(self):
  if self.running:self.cancel.set();self.answer.set();self.cont.configure(state='disabled');self.status.set('Stopping — keep external power connected; verify Battery OFF manually if required.')
 def drain(self):
  self.diag.pulse()
  try:
   while True:
    k,v=self.events.get_nowait()
    if k=='row':self.tree.insert('','end',values=(v['stage'],v['item'],v['actual'],v['result']),tags=(v['result'],));self.tree.yview_moveto(1)
    elif k=='stage':self.status.set(v)
    elif k=='prompt':
     if not self.cancel.is_set():self.prompt_pending=True;self.status.set(v);self.cont.configure(state='normal')
    elif k=='done':
     result,path=v;self.running=False;self.prompt_pending=False;self.lock(False);self.status.set(result+' | '+path);self.banner.configure(bg='#dff1e5' if result=='PASS' else '#fce5e5',fg='#17643b' if result=='PASS' else '#a12626');self.last_dir=path;self.diag.log('TEST_COMPLETE',result=result)
  except queue.Empty:pass
  self.root.after(100,self.drain)
 def open_records(self):
  p=ROOT/'records';p.mkdir(exist_ok=True)
  if hasattr(os,'startfile'):os.startfile(str(p))
  else:messagebox.showinfo(APP,str(p))
 def close(self):
  if self.running:messagebox.showwarning(APP,'Stop and wait for records before closing.');return
  self.diag.shutdown();self.root.destroy()
if __name__=='__main__':
 root=tk.Tk();App(root);root.mainloop()
