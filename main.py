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
STAGES=[('Ethernet','Checking the Ethernet link speed (100 Mbps).'),('System','Logging in and reading DUT identity / approved firmware.'),('LTE / SIM','Reading LTE and SIM information.'),('Initial Power','Checking AC, RMDU, Solar and Battery OFF.'),('PSE Output','Checking all four connected PSE loads and eFuse states.'),('Battery Enable','Preparing the Battery Switch test.'),('Door Switch','Preparing the Door Switch test.'),('Battery Inspection','Checking battery shipment specifications.'),('Solar Removal','Preparing Solar VDC input removal.'),('AC Removal','Preparing AC input removal.'),('Battery Shutdown','Automatically shutting down battery; keep RMDU connected.'),('Final Identity','Verifying final SN and MAC against GUI inputs.')]
MAIN_KEYS=('po','sn','mac','ip')
FIELDS=[('Operator','operator',''),('PO','po',''),('DUT IP','ip','192.168.1.1'),('Approved FW','FW',''),('Username','user','admin'),('Password','password','admin'),('Scan SN (15 chars)','sn',''),('Scan MAC','mac','')]
PRODUCTION_KEYS=('operator','FW','user','password')

def read_production_txt(path):
 c=configparser.ConfigParser(interpolation=None);c.read(path,encoding='utf-8-sig');g=c['GENERAL'];d=c['DEVICE']
 if g['MODEL']!='OPH-4941':raise ValueError()
 data={'po':g['CUSTOMER_PO'].strip(),'ip':d['DUT_IP'].strip(),'FW':d['APPROVED_FW'].strip()}
 if not all(data.values()):raise ValueError()
 ipaddress.IPv4Address(data['ip'])
 return data

class App:
 def __init__(self,root):
  self.root=root;root.title(APP);root.geometry('1060x720');root.minsize(800,590)
  self.events=queue.Queue();self.cancel=threading.Event();self.answer=threading.Event();self.running=False;self.prompt_pending=False;self.entries=[];self.settings_path=ROOT/'config/fqc_settings.json';self.settings_error='';self.last_dir=None
  try:self.settings=load_settings(self.settings_path)
  except Exception:self.settings=dict(DEFAULTS);self.settings_error='Settings file invalid. Review and save defaults before testing.'
  self.diag=GuiDiagnostics(ROOT/'records/GUI_Diagnostics');self.diag.start();root.protocol('WM_DELETE_WINDOW',self.close)
  style=ttk.Style(root);style.configure('TNotebook.Tab',font=('Arial',11,'bold'),padding=(14,7));style.configure('Action.TButton',font=('Arial',11,'bold'),padding=(12,8));style.configure('Treeview',rowheight=24)
  self.nb=ttk.Notebook(root);self.nb.pack(fill='both',expand=True,padx=8,pady=8)
  self.test=ttk.Frame(self.nb,padding=10);self.prod=ttk.Frame(self.nb,padding=12);self.cfg=ttk.Frame(self.nb,padding=10);self.rec=ttk.Frame(self.nb,padding=15)
  for frame,label in [(self.test,'FQC Test'),(self.prod,'Production Data'),(self.cfg,'Settings'),(self.rec,'Test Records')]:self.nb.add(frame,text=label)
  self.vars={k:tk.StringVar(value=v) for _,k,v in FIELDS};self.field_entries={};fields={k:(label,k,v) for label,k,v in FIELDS}
  def field(parent,key,row,col):
   label,_,_=fields[key];cell=ttk.Frame(parent);cell.grid(row=row,column=col,sticky='ew',padx=6,pady=4);parent.columnconfigure(col,weight=1)
   ttk.Label(cell,text=label,font=('Arial',10,'bold')).pack(anchor='w');e=ttk.Entry(cell,textvariable=self.vars[key],show='*' if key=='password' else '',width=16,font=('Arial',11));e.pack(fill='x');self.entries.append(e);return e
  top=ttk.LabelFrame(self.test,text='DUT Identification',padding=6);top.pack(fill='x')
  for i,key in enumerate(MAIN_KEYS):self.field_entries[key]=field(top,key,0,i)
  self.field_entries['sn'].bind('<Return>',lambda _:self.field_entries['mac'].focus_set());self.field_entries['mac'].bind('<Return>',lambda _:self.start())
  ttk.Label(self.prod,text='Production Data / Test Setup',font=('Arial',16,'bold')).pack(anchor='w',pady=(0,8))
  ttk.Label(self.prod,text='Enter operator and approved firmware. PO is entered only on the FQC Test page.',wraplength=680,justify='left').pack(anchor='w',pady=(0,6))
  lot=ttk.LabelFrame(self.prod,text='Operator / Approved FW / Login',padding=8);lot.pack(fill='x')
  for i,key in enumerate(PRODUCTION_KEYS):field(lot,key,i//2,i%2)
  self.direct=tk.BooleanVar();self.sample=tk.BooleanVar(value=False)
  setup=ttk.LabelFrame(self.prod,text='Required Fixture Confirmation',padding=8);setup.pack(fill='x',pady=8)
  ttk.Label(setup,text='Direct PC-to-DUT Ethernet. AC, RMDU and Solar connected. Four approved loads. Battery initially OFF.',wraplength=680,justify='left').pack(anchor='w')
  self.direct_cb=ttk.Checkbutton(setup,text='I confirm the approved fixture and initial connections.',variable=self.direct);self.direct_cb.pack(anchor='w',pady=6)
  self.sample_cb=ttk.Checkbutton(setup,text='Engineering sample mode (temporary SN; NEVER release PASS)',variable=self.sample);self.sample_cb.pack(anchor='w')
  controls=ttk.Frame(self.prod);controls.pack(fill='x',pady=6)
  self.import_btn=ttk.Button(controls,text='Import Production TXT',command=self.import_lot);self.import_btn.pack(side='left')
  ttk.Button(controls,text='Back to FQC Test',command=lambda:self.nb.select(self.test)).pack(side='right')
  self.mode_text=tk.StringVar();self.setup_hint=ttk.Label(self.test,textvariable=self.mode_text,foreground='#37516b');self.setup_hint.pack(anchor='w',pady=(5,0))
  def mode_changed(*_):self.mode_text.set(('Fixture confirmed' if self.direct.get() else 'Setup required: open Production Data')+'  |  '+('ENGINEERING SAMPLE - NO RELEASE PASS' if self.sample.get() else 'PRODUCTION MODE'))
  self.direct.trace_add('write',mode_changed);self.sample.trace_add('write',mode_changed);mode_changed()
  bar=ttk.Frame(self.test);bar.pack(fill='x',side='bottom',pady=(5,0))
  self.start_btn=ttk.Button(bar,text='START FQC TEST',style='Action.TButton',command=self.start);self.start_btn.pack(side='left');self.stop_btn=ttk.Button(bar,text='STOP',style='Action.TButton',command=self.stop,state='disabled');self.stop_btn.pack(side='left',padx=6);self.open_btn=ttk.Button(bar,text='Open Records',command=self.open_records);self.open_btn.pack(side='right')
  self.stage_text=tk.StringVar(value='READY | 0 / 12');ttk.Label(self.test,textvariable=self.stage_text,font=('Arial',11,'bold')).pack(anchor='w',pady=(7,2))
  self.progress=ttk.Progressbar(self.test,maximum=len(STAGES),mode='determinate');self.progress.pack(fill='x')
  self.action_panel=tk.Frame(self.test,bg='#e6eef8',highlightthickness=1,highlightbackground='#8da6c1');self.action_panel.pack(fill='x',pady=7)
  self.action_title=tk.StringVar(value='NEXT ACTION');self.action_text=tk.StringVar(value='Complete Production Data. Scan SN and MAC. Confirm Battery OFF and four approved loads, then start.')
  self.status=tk.StringVar(value=self.settings_error or 'READY FOR TEST');self.action_heading=tk.Label(self.action_panel,textvariable=self.action_title,font=('Arial',13,'bold'),anchor='w',bg='#e6eef8',fg='#193f69');self.action_heading.pack(fill='x',padx=10,pady=(7,0))
  self.instruction=tk.Label(self.action_panel,textvariable=self.action_text,anchor='w',justify='left',wraplength=900,bg='#e6eef8',fg='#193f69',font=('Arial',12,'bold'));self.instruction.pack(fill='x',padx=10,pady=(3,2));self.instruction.bind('<Configure>',lambda e:self.instruction.configure(wraplength=max(100,e.width-4)))
  action_row=tk.Frame(self.action_panel,bg='#e6eef8');action_row.pack(fill='x',padx=10,pady=(2,7));self.action_row=action_row
  self.banner=tk.Label(action_row,textvariable=self.status,anchor='w',justify='left',wraplength=480,bg='#e6eef8',fg='#193f69',font=('Arial',10,'bold'));self.banner.pack(side='left',fill='x',expand=True);self.banner.bind('<Configure>',lambda e:self.banner.configure(wraplength=max(100,e.width-4)))
  self.cont=ttk.Button(action_row,text='WAITING FOR TEST',style='Action.TButton',command=self.continue_test,state='disabled');self.cont.pack(side='right',padx=(6,0))
  tbl=ttk.Frame(self.test);tbl.pack(fill='both',expand=True)
  self.tree=ttk.Treeview(tbl,columns=('stage','item','expected','actual','result'),show='headings',height=12);self.tree.pack(side='left',fill='both',expand=True);sb=ttk.Scrollbar(tbl,command=self.tree.yview);sb.pack(side='right',fill='y');self.tree.configure(yscrollcommand=sb.set)
  for k,w in [('stage',135),('item',190),('expected',190),('actual',270),('result',80)]:self.tree.heading(k,text=k.title());self.tree.column(k,width=w,minwidth=75)
  for k,c in [('PASS','#17643b'),('FAIL','#b32626'),('ERROR','#b32626'),('INCOMPLETE','#95600b'),('SKIP','#95600b'),('RECORD','#526477')]:self.tree.tag_configure(k,foreground=c)
  self.cfgvars={};self.cfgwidgets=[]
  labels={'soc_min':'SOC minimum (>= %)', 'soc_max':'SOC maximum (< %)', 'soh':'SOH required (%)','pack_min':'Pack minimum (>= mV)','pack_max':'Pack maximum (<= mV)','cell_min':'Minimum cell (> mV)','cell_max':'Maximum cell (< mV)','pse_min':'PSE minimum (>= W)','pse_max':'PSE maximum (<= W)','shutdown_wait':'Shutdown wait (seconds)','operator_wait':'Operator action timeout (seconds)','check_outage':'Require initial Adapter Outage status (optional)','check_rmdu_pse':'Legacy RMDU PSE option (not used in V1.0.6)'}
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
  self.drain_id=root.after(100,self.drain)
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
   data=read_production_txt(p)
   for k,v in data.items():self.vars[k].set(v)
  except Exception:messagebox.showerror(APP,'Invalid OPH-4941 production TXT.')
 def start(self):
  if self.running:return
  try:
   if self.settings_error:raise DataError(self.settings_error)
   if not self.direct.get():self.nb.select(self.prod);raise DataError('Complete Production Data and confirm the approved fixture first.')
   values={k:v.get().strip() for k,v in self.vars.items()};password=self.vars['password'].get();user=values.pop('user');values.pop('password')
   if not all(values[k] for k in ('operator','FW')) or not password or not user:self.nb.select(self.prod);raise DataError('Complete Operator, Approved FW and login fields.')
   if not values['po']:self.nb.select(self.test);self.field_entries['po'].focus_set();raise DataError('Enter PO on the FQC Test page.')
   if not values['sn'] or not values['mac']:raise DataError('Scan or enter both SN and MAC on the FQC Test page.')
   values['engineering_sample']=self.sample.get()
   if not valid_sn(values['sn']) and not (values['engineering_sample'] and re.fullmatch(r'[A-Za-z0-9]{1,32}',values['sn'])):raise DataError('SN must be 15 ASCII alphanumeric characters including letters and digits.')
   values['mac']=mac(values['mac']);client=WebClient(values['ip'],user,password)
   # Reject known identity collisions across test history, but allow same SN/MAC retest.
   for p in (ROOT/'records').glob('*/result.json'):
    old=json.loads(p.read_text(encoding='utf-8'))['meta'];a=old['sn']==values['sn'];b=mac(old['mac'])==values['mac']
    if a!=b:raise DataError('Historical SN / MAC collision')
  except Exception as e:messagebox.showerror(APP,str(e) if isinstance(e,DataError) else 'Invalid setup or record history');return
  self.running=True;self.prompt_pending=False;self.cancel.clear();self.answer.clear();self.tree.delete(*self.tree.get_children());self.lock(True);self.nb.select(self.test);self.stage_text.set('STARTING | 0 / 12');self.progress['value']=0;self.set_action('AUTOMATIC CHECK','Starting inspection. Keep all approved fixture connections unchanged.','Starting inspection...', 'blue');self.cont.configure(text='AUTOMATIC CHECK');settings=dict(self.settings)
  def notify(k,v):self.events.put((k,v))
  def prompt(text):
   self.answer.clear();notify('prompt',text)
   if not self.answer.wait(settings['operator_wait']):raise Abort('Operator action timeout')
   if self.cancel.is_set():raise Abort('Operator stopped')
  def wait(seconds):
   if self.cancel.wait(seconds):raise Abort('Operator stopped')
  def worker():
   try:
    r=Engine(client,values,settings,ethernet,prompt,notify,wait,self.cancel.is_set).run();path=persist(ROOT/'records',r);notify('done',(r['overall'],str(path),r['rows']))
   except Exception as e:notify('done',('ERROR','Record / runtime error: '+type(e).__name__,[]))
   finally:client.close()
  threading.Thread(target=worker,daemon=True).start()
 def lock(self,on):
  for w in self.entries+self.cfgwidgets+[self.direct_cb,self.sample_cb,self.import_btn,self.start_btn,self.repair_btn]:w.configure(state='disabled' if on else 'normal')
  self.stop_btn.configure(state='normal' if on else 'disabled');self.cont.configure(state='disabled')
 def set_action(self,title,text,status,color='blue'):
  bg,fg={'blue':('#e6eef8','#193f69'),'amber':('#fff1cf','#74450b'),'green':('#dff1e5','#17643b'),'red':('#fce5e5','#a12626')}[color]
  self.action_title.set(title);self.action_text.set(text);self.status.set(status);self.action_panel.configure(bg=bg,highlightbackground=fg);self.action_row.configure(bg=bg)
  for w in (self.action_heading,self.instruction,self.banner):w.configure(bg=bg,fg=fg)
 def continue_test(self):
  if self.prompt_pending and self.running and not self.cancel.is_set():
   self.diag.log('OPERATOR_ACK',button=self.cont.cget('text'));self.prompt_pending=False;self.cont.configure(state='disabled',text='CHECKING DUT...');self.action_title.set('CHECKING DUT - KEEP CURRENT STATE');self.status.set('Reading Web status. Please wait...');self.answer.set()
 def stop(self):
  if self.running:self.cancel.set();self.answer.set();self.prompt_pending=False;self.cont.configure(state='disabled',text='STOPPING');self.set_action('STOPPING','Keep external power connected. Verify Battery OFF with an engineer if required.','Stopping test...', 'red')
 def drain(self):
  self.diag.pulse()
  try:
   while True:
    k,v=self.events.get_nowait()
    if k=='row':self.tree.insert('','end',values=(v['stage'],v['item'],v['expected'],v['actual'],v['result']),tags=(v['result'],));self.tree.yview_moveto(1)
    elif k=='stage' and not self.cancel.is_set():
     if v in [x[0] for x in STAGES]:
      idx=[x[0] for x in STAGES].index(v);self.stage_text.set(f'STEP {idx+1:02d} / {len(STAGES)} | {v}');self.progress['value']=idx
      self.set_action('AUTOMATIC CHECK',STAGES[idx][1],'Reading DUT...', 'blue');self.cont.configure(state='disabled',text='AUTOMATIC CHECK')
     else:self.set_action('AUTOMATIC CHECK',v,'Keep external power connected. Please wait...', 'blue')
    elif k=='prompt' and not self.cancel.is_set():
     self.nb.select(self.test);self.prompt_pending=True;self.set_action('OPERATOR ACTION REQUIRED',v['text'],'Complete the physical action before pressing the button.', 'amber');self.cont.configure(state='normal',text=v['button']);self.diag.log('PROMPT_SHOWN',stage=v['stage'],button=v['button'])
    elif k=='poll' and not self.cancel.is_set():self.status.set(v)
    elif k=='done':
     result,path,rows=v;self.running=False;self.prompt_pending=False;self.lock(False);self.cont.configure(text='TEST ENDED');self.last_dir=path;self.diag.log('TEST_COMPLETE',result=result)
     if rows and all(any(r['stage']==stage for r in rows) for stage,_ in STAGES):self.progress['value']=len(STAGES)
     self.stage_text.set('TEST ENDED | '+result)
     counts=result_counts(rows)
     stats=result+' | '+' / '.join(f'{k}: {counts[k]}' for k in ('PASS','FAIL','SKIP','ERROR','INCOMPLETE'))
     bad=[r for r in rows if r['result'] in ('FAIL','ERROR','INCOMPLETE')]
     if result=='PASS':message='Results saved. Open Records to review the summary and detail.'
     elif bad:
      first=bad[0];message=f"{first['stage']} / {first['item']}: {first['actual']} (Expected: {first['expected']})"
      if len(bad)>1:message+=f" | +{len(bad)-1} more; see test records."
      message+=' | Do not release DUT.'
      if any(r['item']=='Battery safety' for r in rows):message+=' Keep external power connected; contact engineering.'
     else:message='Review skipped items and records. Do not release the DUT.' if rows else path
     self.set_action('TEST ENDED',message,stats,'green' if result=='PASS' else 'red')
     if bad:
      for item in self.tree.get_children():
       if set(self.tree.item(item,'tags')) & {'FAIL','ERROR','INCOMPLETE'}:self.tree.see(item);self.tree.selection_set(item);break

  except queue.Empty:pass
  self.drain_id=self.root.after(100,self.drain)
 def open_records(self):
  p=ROOT/'records';p.mkdir(exist_ok=True)
  if hasattr(os,'startfile'):os.startfile(str(p))
  else:messagebox.showinfo(APP,str(p))
 def close(self):
  if self.running:messagebox.showwarning(APP,'Stop and wait for records before closing.');return
  self.root.after_cancel(self.drain_id);self.diag.shutdown();self.root.destroy()
if __name__=='__main__':
 root=tk.Tk();App(root);root.mainloop()
