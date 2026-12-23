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
from lot_tracking import (StationLock,standard_quantity,quantities,make_plan,find_plan,ensure_plan,active_plan,history,progress as lot_progress,check_start)
ROOT=Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
ASSET_ROOT=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
APP='OPH-4941 FQC Test Tool V'+VERSION
STAGES=[('Ethernet','Checking the Ethernet link speed (100 Mbps).'),('System','Logging in and reading DUT identity / approved firmware.'),('LTE / SIM','Checking LTE module and SIM card detection.'),('Initial Power','Checking AC, RMDU, Solar and Battery OFF.'),('PSE Output','Checking all four connected PSE loads and eFuse states.'),('Battery Enable','Preparing the Battery Switch test.'),('Door Switch','Preparing the Door Switch test.'),('Battery Inspection','Checking battery shipment specifications.'),('Solar Removal','Preparing Solar VDC input removal.'),('AC Removal','Preparing AC input removal, then checking BMSID.'),('Battery Shutdown','Automatically shutting down battery; keep RMDU connected.'),('Final Identity','Verifying final SN and MAC against GUI inputs.')]
STAGE_LABEL={'AC Removal':'AC Removal / BMSID'}
MAIN_KEYS=('po','sn','mac','ip')
FIELDS=[('Operator','operator',''),('PO','po',''),('DUT IP','ip','192.168.1.1'),('Approved FW','FW',''),('Username','user','admin'),('Password','password','admin'),('Scan SN (15 chars)','sn',''),('Scan MAC','mac','')]
PRODUCTION_KEYS=('operator','FW','user','password')
FIELDS += [(label,key,'') for label,key in zip(('SN Start','SN End','MAC Start','MAC End'),RANGE_KEYS)]

def read_production_txt(path):
 c=configparser.ConfigParser(interpolation=None);c.read(path,encoding='utf-8-sig');g=c['GENERAL'];d=c['DEVICE']
 if g['MODEL']!='OPH-4941':raise ValueError()
 data={'po':g['CUSTOMER_PO'].strip(),'ip':d['DUT_IP'].strip(),'FW':d['APPROVED_FW'].strip()}
 if not all(data.values()):raise ValueError()
 ipaddress.IPv4Address(data['ip'])
 # Old TXT files explicitly clear range inputs rather than inheriting a previous lot.
 data.update(validate_ranges(dict({k:c.get('RANGE',k,fallback='') for k in RANGE_KEYS},engineering_sample=True)))
 return data

def stage_completed(rows):
 return bool(rows) and not any(r['result'] in ('SKIP','ERROR','INCOMPLETE') for r in rows)
def flow_state(stage,rows,active,finished):
 if not rows:return ('RUNNING','Reading / awaiting action') if stage==active else ('SKIP','Not executed') if finished else ('PENDING','')
 bad=[r for r in rows if r['result'] in ('FAIL','ERROR','INCOMPLETE','SKIP')]
 if bad:
  status=next(k for k in ('ERROR','FAIL','INCOMPLETE','SKIP') if any(r['result']==k for r in bad))
  first=next(r for r in bad if r['result']==status)
  return status,first['item']+': '+first['actual']
 if stage==active and not finished:return 'RUNNING',rows[-1]['item']+': '+rows[-1]['actual']
 d={r['item']:r['actual'] for r in rows}
 if stage=='PSE Output':
  actual=' / '.join(d.get(k,'-') for k in MPS[16:20])+' W'
 elif stage=='Battery Inspection':actual='SOC '+d.get('SOC','-')+' / SOH '+d.get('SOH','-')
 elif stage=='AC Removal':actual='Adapter Power: '+d.get('Adapter Power','-')+' / BMSID: '+d.get('BMSID data availability','-')
 elif stage=='System':actual='SN / MAC / FW matched; ranges checked'
 elif stage=='Battery Shutdown':actual='Battery Power: OFF / PSE '+ '/'.join({'YES':'ON','NO':'OFF'}.get(d.get(k),'-') for k in MPS[10:14])
 elif stage=='Final Identity':actual='SN / MAC matched'
 elif stage=='Initial Power':actual='AC / RMDU / Solar ON; Battery OFF'
 elif stage=='Battery Enable':actual='Battery Power: '+d.get('Battery Power','-')
 elif stage=='Door Switch':actual=d.get('Door open','-')+' → '+d.get('Door closed','-')+(' → '+d['Door released'] if 'Door released' in d else '')
 elif stage=='LTE / SIM':actual='LTE '+d.get('LTE Module','-')+' / SIM '+d.get('SIM Card','-')
 else:actual=rows[-1]['item']+': '+rows[-1]['actual']
 return ('RECORD' if all(r['result']=='RECORD' for r in rows) else 'PASS'),actual
def display_results(rows,official):
 functional=overall([r for r in rows if r['item']!='Engineering sample mode']) if rows else 'ERROR'
 if official=='ERROR':functional='ERROR'
 release='PASS' if official=='PASS' else 'HOLD (Engineering)' if any(r['item']=='Engineering sample mode' for r in rows) else 'HOLD'
 return functional,release
def battery_display(rows):
 if any(r['item']=='Battery safety' for r in rows):return 'UNVERIFIED'
 for r in reversed(rows):
  if r['stage']=='Battery Shutdown' and r['item']=='Battery OFF verification':return 'OFF VERIFIED' if r['result']=='PASS' else 'UNVERIFIED'
  if r['stage']=='Battery Enable' and r['item']=='Battery Power' and r['actual']=='YES':return 'ON (last read)'
  if r['stage']=='Initial Power' and r['item']=='Battery Power':return 'OFF (initial)' if r['actual']=='NO' else 'ON (initial)'
 return 'UNVERIFIED'

class App:
 def __init__(self,root):
  self.station_lock=StationLock(ROOT/'records')
  self.root=root;root.title(APP);root.geometry('1240x800');root.minsize(800,590)
  self.icon_ok=False
  if os.name=='nt':
   try:
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Comtrend.OPH4941.FQC')
    root.iconbitmap(default=str(ASSET_ROOT/'CT_White.ico'));self.icon_ok=True
   except Exception as e:raise DataError('Company icon could not be loaded: '+type(e).__name__) from e
  else:
   # Windows uses the bundled original ICO; Linux GUI smoke uses its decoded PNG.
   try:
    from PIL import Image,ImageTk
    self.icon_image=ImageTk.PhotoImage(Image.open(ASSET_ROOT/'CT_White.ico'))
    root.iconphoto(True,self.icon_image);self.icon_ok=True
   except Exception:pass
  self.lot_id=tk.StringVar(value='1');self.lot_qty=tk.StringVar();self.sample_qty=tk.StringVar()
  self.plan_text=tk.StringVar(value='Enter lot quantity');self.lot_line=tk.StringVar(value='Lot not selected')
  self.lot_counts=tk.StringVar(value='Completed 0 / — | PASS 0 | FAIL 0 | Remaining —')
  self.lot_extra=tk.StringVar(value='NOT STARTED');self.lot_refresh_id=None;self.lot_history=[]
  self.events=queue.Queue();self.cancel=threading.Event();self.answer=threading.Event();self.running=False;self.prompt_pending=False;self.prompt_token=None;self.live_token=None;self.ack_token=None;self.action_lock=threading.Lock();self.enter_down=False;self.enter_release_id=None;self.entries=[];self.settings_path=ROOT/'config/fqc_settings.json';self.settings_error='';self.last_dir=None
  try:self.settings=load_settings(self.settings_path)
  except Exception:self.settings=dict(DEFAULTS);self.settings_error='Settings file invalid. Review and save defaults before testing.'
  self.diag=GuiDiagnostics(ROOT/'records/GUI_Diagnostics');self.diag.start();root.protocol('WM_DELETE_WINDOW',self.close)
  style=ttk.Style(root);style.configure('Flow.Treeview',rowheight=20,font=('Arial',10));style.configure('Flow.Treeview.Heading',font=('Arial',10,'bold'));style.configure('Detail.Treeview',rowheight=21,font=('Arial',9));style.configure('TNotebook.Tab',font=('Arial',11,'bold'),padding=(14,7));style.configure('Action.TButton',font=('Arial',11,'bold'),padding=(10,5));style.configure('Treeview',rowheight=24)
  # Native Windows themes ignore selected-tab background maps. Explicit buttons
  # preserve the existing Notebook pages and the rest of the native theme.
  style.layout('FQC.TNotebook.Tab',[])
  tabs=tk.Frame(root,bg='#e1e5ea');tabs.pack(fill='x',padx=8,pady=(6,0))
  self.nb=ttk.Notebook(root,style='FQC.TNotebook');self.nb.pack(fill='both',expand=True,padx=8,pady=(0,6))
  self.test=ttk.Frame(self.nb,padding=10);self.prod=ttk.Frame(self.nb,padding=12);self.cfg=ttk.Frame(self.nb,padding=10);self.rec=ttk.Frame(self.nb,padding=15)
  self.tab_buttons={}
  for frame,label in [(self.test,'FQC Test'),(self.prod,'Production Data'),(self.cfg,'Settings'),(self.rec,'Test Records')]:
   self.nb.add(frame,text=label)
   b=tk.Button(tabs,text=label,command=lambda f=frame:self.nb.select(f),font=('Arial',11,'bold'),relief='flat',bd=0,padx=14,pady=7,takefocus=True)
   b.pack(side='left',padx=(0,2));self.tab_buttons[str(frame)]=b
   b.bind('<Enter>',lambda e,b=b:b.configure(bg='#c9e1f4') if str(b)!=str(self.tab_buttons.get(self.nb.select())) else None)
   b.bind('<Leave>',lambda e:self.paint_tabs())
  self.nb.bind('<<NotebookTabChanged>>',lambda e:self.paint_tabs())
  self.paint_tabs()
  # Scrollable production setup, keeping navigation controls fixed at the bottom.
  controls=ttk.Frame(self.prod);controls.pack(side='bottom',fill='x',pady=(4,0))
  wrap=ttk.Frame(self.prod);wrap.pack(fill='both',expand=True)
  canvas=tk.Canvas(wrap,highlightthickness=0);canvas.pack(side='left',fill='both',expand=True)
  sb=ttk.Scrollbar(wrap,command=canvas.yview);sb.pack(side='right',fill='y');canvas.configure(yscrollcommand=sb.set)
  prod_content=ttk.Frame(canvas);win=canvas.create_window((0,0),window=prod_content,anchor='nw')
  prod_content.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
  canvas.bind('<Configure>',lambda e:canvas.itemconfigure(win,width=e.width))
  self.prod_canvas=canvas
  root.bind('<MouseWheel>',lambda e:canvas.yview_scroll(-int(e.delta/120),'units') if self.nb.select()==str(self.prod) else None,add='+')
  self.vars={k:tk.StringVar(value=v) for _,k,v in FIELDS};self.field_entries={};fields={k:(label,k,v) for label,k,v in FIELDS}
  def field(parent,key,row,col):
   label,_,_=fields[key];cell=ttk.Frame(parent);cell.grid(row=row,column=col,sticky='ew',padx=6,pady=4);parent.columnconfigure(col,weight=1)
   ttk.Label(cell,text=label,font=('Arial',10,'bold')).pack(anchor='w');e=ttk.Entry(cell,textvariable=self.vars[key],show='*' if key=='password' else '',width=16,font=('Arial',11));e.pack(fill='x');self.entries.append(e);return e
  top=ttk.LabelFrame(self.test,text='DUT Identification',padding=6);top.pack(fill='x')
  for i,key in enumerate(MAIN_KEYS):self.field_entries[key]=field(top,key,0,i)
  self.field_entries['sn'].bind('<Return>',lambda _:self.field_entries['mac'].focus_set());self.field_entries['mac'].bind('<Return>',lambda _:self.start())
  ttk.Label(prod_content,text='Production Data / Test Setup',font=('Arial',16,'bold')).pack(anchor='w',pady=(0,8))
  ttk.Label(prod_content,text='Enter operator, approved firmware and production SN/MAC range. PO is entered only on the FQC Test page.',wraplength=680,justify='left').pack(anchor='w',pady=(0,6))
  lot=ttk.LabelFrame(prod_content,text='Operator / Approved FW / Login',padding=8);lot.pack(fill='x')
  for i,key in enumerate(PRODUCTION_KEYS):field(lot,key,i//2,i%2)
  ranges=ttk.LabelFrame(prod_content,text='SN / MAC Range (inclusive)',padding=8);ranges.pack(fill='x',pady=(8,0))
  for i,key in enumerate(RANGE_KEYS):field(ranges,key,i//2,i%2)
  self.direct=tk.BooleanVar();self.sample=tk.BooleanVar(value=False)
  sampling=ttk.LabelFrame(prod_content,text='Sampling Plan | Normal / Level II / AQL 0.4',padding=6);sampling.pack(fill='x',pady=(6,0))
  vcmd=(root.register(lambda p:p=='' or (len(p)<=9 and bool(re.fullmatch(r'[0-9]+',p)))),'%P')
  self.lot_widgets=[]
  for i,(label,var) in enumerate((('Lot ID (within PO)',self.lot_id),('Lot Quantity (pcs)',self.lot_qty),('Sample Quantity (Optional)',self.sample_qty))):
   cell=ttk.Frame(sampling);cell.grid(row=0,column=i,sticky='ew',padx=4);sampling.columnconfigure(i,weight=1)
   ttk.Label(cell,text=label,font=('Arial',10,'bold')).pack(anchor='w')
   e=ttk.Entry(cell,textvariable=var,width=15,validate='key' if i else 'none',validatecommand=vcmd);e.pack(fill='x');self.lot_widgets.append(e)
  ttk.Label(sampling,textvariable=self.plan_text,foreground='#164a80',wraplength=680).grid(row=1,column=0,columnspan=3,sticky='w',padx=4,pady=(5,0))
  self.load_lot_btn=ttk.Button(sampling,text='Load Saved Lot',command=self.load_selected_lot)
  self.load_lot_btn.grid(row=2,column=0,sticky='w',padx=4,pady=3)
  ttk.Label(sampling,text='Blank sample = AUTO. Saved lot plan is locked after first start.').grid(row=2,column=1,columnspan=2,sticky='w')
  setup=ttk.LabelFrame(prod_content,text='Required Fixture Confirmation',padding=8);setup.pack(fill='x',pady=8)
  ttk.Label(setup,text='Direct PC-to-DUT Ethernet. AC, RMDU and Solar connected. Four approved loads. Battery initially OFF.',wraplength=680,justify='left').pack(anchor='w')
  self.direct_cb=ttk.Checkbutton(setup,text='I confirm the approved fixture and initial connections.',variable=self.direct);self.direct_cb.pack(anchor='w',pady=6)
  self.sample_cb=ttk.Checkbutton(setup,text='Engineering sample mode (temporary SN; NEVER release PASS)',variable=self.sample);self.sample_cb.pack(anchor='w')
  self.import_btn=ttk.Button(controls,text='Import Production TXT',command=self.import_lot);self.import_btn.pack(side='left')
  ttk.Button(controls,text='Back to FQC Test',command=lambda:self.nb.select(self.test)).pack(side='right')
  self.mode_text=tk.StringVar();self.setup_hint=ttk.Label(self.test,textvariable=self.mode_text,foreground='#37516b');self.setup_hint.pack(anchor='w',pady=(5,0))
  def mode_changed(*_):self.mode_text.set(('Fixture confirmed' if self.direct.get() else 'Setup required: open Production Data')+'  |  '+('ENGINEERING SAMPLE - NO RELEASE PASS' if self.sample.get() else 'PRODUCTION MODE'))
  self.direct.trace_add('write',mode_changed);self.sample.trace_add('write',mode_changed);mode_changed()
  batch=ttk.Frame(self.test);batch.pack(fill='x',pady=(3,0))
  lot_head=ttk.Frame(batch);lot_head.pack(fill='x')
  ttk.Label(lot_head,textvariable=self.lot_line,font=('Arial',10,'bold'),foreground='#164a80').pack(side='left')
  ttk.Label(lot_head,textvariable=self.lot_extra,font=('Arial',9),foreground='#37516b').pack(side='left',padx=(12,0))
  ttk.Label(batch,textvariable=self.lot_counts,font=('Arial',10)).pack(anchor='w')
  # Compact flow dashboard: fixed stage overview on the left, controls on the right.
  self.rows=[];self.active_stage=None;self.follow=True;self.detail_stage=None;self.finished=False
  body=ttk.Frame(self.test);body.pack(fill='both',expand=True,pady=(6,0));body.columnconfigure(0,weight=1,minsize=330);body.columnconfigure(1,weight=0,minsize=270);body.rowconfigure(0,weight=1)
  left=ttk.Frame(body);left.grid(row=0,column=0,sticky='nsew',padx=(0,8));left.columnconfigure(0,weight=1);left.rowconfigure(1,weight=0);left.rowconfigure(3,weight=1)
  flow_header=ttk.Frame(left);flow_header.grid(row=0,column=0,sticky='ew',pady=(0,4))
  ttk.Label(flow_header,text='FQC TEST FLOW',font=('Arial',11,'bold')).pack(side='left')
  self.stage_text=tk.StringVar(value='READY | 0 / 12');ttk.Label(flow_header,textvariable=self.stage_text,font=('Arial',10,'bold')).pack(side='right')
  overview=ttk.Frame(left);overview.grid(row=1,column=0,sticky='nsew');overview.rowconfigure(0,weight=1);overview.columnconfigure(0,weight=1)
  self.flow=ttk.Treeview(overview,columns=('step','stage','result','actual'),show='headings',height=12,style='Flow.Treeview',selectmode='browse')
  self.flow.grid(row=0,column=0,sticky='nsew');ys=ttk.Scrollbar(overview,command=self.flow.yview);ys.grid(row=0,column=1,sticky='ns');self.flow.configure(yscrollcommand=ys.set)
  for key,title,w,minimum,stretch in [('step','Step',44,38,False),('stage','Test Item',152,100,True),('result','Status',90,75,False),('actual','Actual / Detail',255,95,True)]:
   self.flow.heading(key,text=title);self.flow.column(key,width=w,minwidth=minimum,stretch=stretch,anchor='center' if key in ('step','result') else 'w')
  left.bind('<Configure>',lambda e:self.flow.configure(height=max(4,min(12,(e.height-110)//20))))
  self.flow.bind('<<TreeviewSelect>>',self.select_stage);self.flow.bind('<Configure>',lambda _:self.flow.see(self.active_stage) if self.follow and self.active_stage and self.flow.exists(self.active_stage) else None)
  detail_header=ttk.Frame(left);detail_header.grid(row=2,column=0,sticky='ew',pady=(6,3))
  self.detail_title=tk.StringVar(value='CHECK DETAILS')
  ttk.Label(detail_header,textvariable=self.detail_title,font=('Arial',10,'bold')).pack(side='left')
  ttk.Button(detail_header,text='All checks',command=self.show_all).pack(side='right')
  ttk.Button(detail_header,text='Follow current',command=self.follow_current).pack(side='right',padx=4)
  detail=ttk.Frame(left);detail.grid(row=3,column=0,sticky='nsew');detail.columnconfigure(0,weight=1);detail.rowconfigure(0,weight=1)
  self.tree=ttk.Treeview(detail,columns=('item','expected','actual','result'),show='headings',height=4,style='Detail.Treeview')
  self.tree.grid(row=0,column=0,sticky='nsew');vs=ttk.Scrollbar(detail,command=self.tree.yview);vs.grid(row=0,column=1,sticky='ns');hs=ttk.Scrollbar(detail,orient='horizontal',command=self.tree.xview);hs.grid(row=1,column=0,sticky='ew');self.tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
  for k,w in [('item',175),('expected',135),('actual',155),('result',85)]:self.tree.heading(k,text=k.title());self.tree.column(k,width=w,minwidth=70)
  for k,bg,fg in [('PASS','#dcf4e5','#14633a'),('FAIL','#fbe2e3','#a62b2b'),('ERROR','#fbe2e3','#a62b2b'),('INCOMPLETE','#fff1d1','#85550b'),('SKIP','#eeeef0','#626b75'),('RECORD','#e9eff7','#405b79'),('RUNNING','#dceeff','#145486'),('WAIT','#fff1d1','#85550b'),('PENDING','#f5f7fa','#697586')]:
   for tr in (self.flow,self.tree):tr.tag_configure(k,background=bg,foreground=fg)
  right=ttk.Frame(body,width=410);right.grid(row=0,column=1,sticky='nsew');right.grid_propagate(False)
  right.columnconfigure(0,weight=1);right.rowconfigure(1,weight=1)
  ttk.Label(right,text='CURRENT ACTION',font=('Arial',11,'bold')).grid(row=0,column=0,sticky='w',pady=(0,4))
  self.action_panel=tk.Frame(right,bg='#e6eef8',highlightthickness=1,highlightbackground='#8da6c1');self.action_panel.grid(row=1,column=0,sticky='nsew')
  self.action_title=tk.StringVar(value='READY');self.action_text=tk.StringVar(value='Complete Production Data. Scan SN and MAC. Confirm Battery OFF and four approved loads, then start.')
  self.status=tk.StringVar(value=self.settings_error or 'READY FOR TEST')
  self.action_heading=tk.Label(self.action_panel,textvariable=self.action_title,font=('Arial',11,'bold'),anchor='w',justify='left',wraplength=250,bg='#e6eef8',fg='#193f69');self.action_heading.pack(fill='x',padx=9,pady=(5,2))
  # Scrollable action text keeps long instructions and safety warnings readable at small sizes.
  inst_frame=tk.Frame(self.action_panel,bg='#e6eef8');inst_frame.pack(fill='both',expand=True,padx=1)
  self.instruction=tk.Text(inst_frame,height=5,width=1,wrap='word',font=('Arial',10),relief='flat',borderwidth=0,bg='#e6eef8',fg='#193f69',padx=8,pady=3,cursor='arrow');self.instruction.pack(side='left',fill='both',expand=True);inst_scroll=ttk.Scrollbar(inst_frame,command=self.instruction.yview);inst_scroll.pack(side='right',fill='y');self.instruction.configure(state='disabled',yscrollcommand=inst_scroll.set)
  self.action_text.trace_add('write',lambda *_:self.refresh_instruction());self.refresh_instruction()
  self.action_row=tk.Frame(self.action_panel,bg='#e6eef8');self.action_row.pack(side='bottom',fill='x',padx=7,pady=(1,3),before=inst_frame)
  self.banner=tk.Label(self.action_row,textvariable=self.status,anchor='w',justify='left',wraplength=245,bg='#e6eef8',fg='#193f69',font=('Arial',9));
  self.cont=ttk.Button(self.action_row,text='WAITING FOR TEST',style='Action.TButton',command=self.continue_test,state='disabled');self.cont.pack(side='bottom',fill='x',pady=(2,0));self.banner.pack(fill='x')
  self.cont.bind('<KeyPress-Return>',self.enter_press);self.cont.bind('<KeyPress-KP_Enter>',self.enter_press)
  root.bind('<KeyPress-Return>',self.enter_press);root.bind('<KeyPress-KP_Enter>',self.enter_press)
  root.bind('<KeyRelease-Return>',self.enter_release);root.bind('<KeyRelease-KP_Enter>',self.enter_release)
  root.bind('<FocusOut>',lambda e:self.enter_release(e) if e.widget==root else None)
  result_panel=ttk.LabelFrame(right,text='RESULT / RELEASE',padding=4);result_panel.grid(row=2,column=0,sticky='ew',pady=(6,0))
  result_head=ttk.Frame(result_panel);result_head.pack(fill='x')
  self.result_text=tk.StringVar(value='NOT STARTED');self.result_label=tk.Label(result_head,textvariable=self.result_text,font=('Arial',15,'bold'),fg='#526477',anchor='w');self.result_label.pack(side='left')
  self.release_text=tk.StringVar(value='Release: NOT TESTED');self.release_label=tk.Label(result_head,textvariable=self.release_text,font=('Arial',10,'bold'),fg='#526477',anchor='w',justify='left',wraplength=248);self.release_label.pack(side='left',fill='x',expand=True,padx=(5,0))
  self.battery_text=tk.StringVar(value='Battery: UNVERIFIED');ttk.Label(result_panel,textvariable=self.battery_text,font=('Arial',10,'bold')).pack(anchor='w',pady=(2,0))
  self.count_text=tk.StringVar(value='PASS 0  |  FAIL 0  |  ERROR 0');self.count_label=ttk.Label(result_panel,textvariable=self.count_text,font=('Arial',9),wraplength=380,justify='left');self.count_label.pack(anchor='w',pady=(3,0))
  self.progress=ttk.Progressbar(right,maximum=len(STAGES),mode='determinate');self.progress.grid(row=3,column=0,sticky='ew',pady=(6,4))
  bar=ttk.Frame(right);bar.grid(row=4,column=0,sticky='ew');bar.columnconfigure(0,weight=1);bar.columnconfigure(1,weight=1)
  self.start_btn=tk.Button(bar,text='START FQC TEST',command=self.start,bg='#16794c',fg='white',activebackground='#12643f',activeforeground='white',font=('Arial',10,'bold'),relief='flat',pady=4);self.start_btn.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,5))
  self.stop_btn=tk.Button(bar,text='STOP',command=self.stop,state='disabled',bg='#ba3434',fg='white',activebackground='#a32b2b',activeforeground='white',font=('Arial',10,'bold'),relief='flat',pady=3);self.stop_btn.grid(row=1,column=0,sticky='ew',padx=(0,3))
  self.open_btn=ttk.Button(bar,text='Open Records',command=self.open_records);self.open_btn.grid(row=1,column=1,sticky='ew',padx=(3,0))
  def resize_action(event):
   width=max(270,min(550,int(event.width*.34)))
   if int(right.cget('width'))!=width:right.configure(width=width)
   for label in (self.action_heading,self.banner,self.count_label):label.configure(wraplength=max(220,width-30))
   self.release_label.configure(wraplength=max(110,width-140))
  body.bind('<Configure>',resize_action)
  self.reset_flow()
  self.cfgvars={};self.cfgwidgets=[]
  labels={'soc_min':'SOC minimum (>= %)', 'soc_max':'SOC maximum (< %)', 'soh':'SOH minimum (>= %)','pack_min':'Pack minimum (>= mV)','pack_max':'Pack maximum (<= mV)','cell_min':'Minimum cell (> mV)','cell_max':'Maximum cell (< mV)','pse_min':'PSE minimum (>= W)','pse_max':'PSE maximum (<= W)','shutdown_wait':'Shutdown wait (seconds)','operator_wait':'Operator reminder (seconds)','check_outage':'Require initial Adapter Outage status (optional)','check_rmdu_pse':'Legacy option (RMDU PSE check is now mandatory)','recovery_threshold':'Recovery threshold (seconds)','ping_count':'Recovery Ping packets','recovery_attempts':'Max recovery attempts'}
  for i,(k,v) in enumerate(self.settings.items()):
   self.cfgvars[k]=tk.BooleanVar(value=v) if isinstance(v,bool) else tk.StringVar(value=str(v));row=i//2;col=(i%2)*2
   if isinstance(v,bool):w=ttk.Checkbutton(self.cfg,text=labels[k],variable=self.cfgvars[k]);w.grid(row=row,column=col,columnspan=2,sticky='w',pady=8)
   else:
    ttk.Label(self.cfg,text=labels[k]).grid(row=row,column=col,sticky='w',padx=5,pady=8);w=ttk.Entry(self.cfg,textvariable=self.cfgvars[k],width=12);w.grid(row=row,column=col+1,padx=5)
   if k=='check_rmdu_pse':w.grid_remove()
   self.cfgwidgets.append(w)
  self.cfgwidgets.extend([ttk.Button(self.cfg,text='Save Settings',command=self.save_settings),ttk.Button(self.cfg,text='Restore Default',command=self.restore)])
  self.cfgwidgets[-2].grid(row=10,column=0,pady=15);self.cfgwidgets[-1].grid(row=10,column=1,pady=15)
  ttk.Label(self.cfg,text='QA / engineering use only. Confirm approved limits and fixture before production.').grid(row=11,column=0,columnspan=4,sticky='w')
  ttk.Label(self.rec,text='Test Records / Diagnostics',font=('Arial',15,'bold')).pack(anchor='w',pady=8)
  ttk.Label(self.rec,text='Each test: Summary + Detail Excel. Master is rebuilt from completed result.json files.\nClose Excel before repairing records. Recovery preserves ERROR; retest is required.').pack(anchor='w',pady=8)
  ttk.Button(self.rec,text='Open Records Folder',command=self.open_records).pack(anchor='w',pady=5)
  self.repair_btn=ttk.Button(self.rec,text='Repair Records / Rebuild Master',command=self.repair);self.repair_btn.pack(anchor='w',pady=5)
  self.drain_id=root.after(100,self.drain)
  for var in (self.lot_id,self.lot_qty,self.sample_qty,self.vars['po'],self.sample):
   var.trace_add('write',lambda *_:self.schedule_lot_refresh())
  try:
   plan=active_plan(ROOT/'records')
   if plan:self.apply_saved_lot(plan)
  except Exception:self.lot_extra.set('Saved lot unavailable — check records.')
  self.refresh_lot()
 def paint_tabs(self):
  for key,b in self.tab_buttons.items():
   selected=key==self.nb.select()
   b.configure(bg='#164a80' if selected else '#e1e5ea',fg='white' if selected else '#344054',activebackground='#164a80' if selected else '#c9e1f4',activeforeground='white' if selected else '#344054')
 def schedule_lot_refresh(self):
  if self.lot_refresh_id is not None:self.root.after_cancel(self.lot_refresh_id)
  self.lot_refresh_id=self.root.after(120,self.refresh_lot)
 def apply_saved_lot(self,p):
  self.vars['po'].set(p['po']);self.lot_id.set(p['lot_id']);self.lot_qty.set(str(p['lot_quantity']))
  self.sample_qty.set('' if p['manual_sample'] is None else str(p['manual_sample']))
  for k in ('FW',*RANGE_KEYS):self.vars[k].set(p[k])
 def load_selected_lot(self):
  if self.running:return
  try:
   p=find_plan(ROOT/'records',self.vars['po'].get(),self.lot_id.get())
   if not p:raise DataError('No saved plan for this PO / Lot ID.')
   self.apply_saved_lot(p);self.refresh_lot()
  except Exception as e:messagebox.showerror(APP,str(e) if isinstance(e,DataError) else 'Cannot load lot.')
 def refresh_lot(self):
  if self.lot_refresh_id is not None:self.root.after_cancel(self.lot_refresh_id)
  self.lot_refresh_id=None
  if self.running:return
  for w in self.lot_widgets[1:]:w.configure(state='normal')
  try:
   if self.sample.get():
    self.plan_text.set('Engineering sample: production sampling not required.')
    self.lot_line.set('Engineering sample — excluded from lot counts');self.lot_counts.set('No production sampling');self.lot_extra.set('NOT APPLICABLE');return
   p=find_plan(ROOT/'records',self.vars['po'].get(),self.lot_id.get()) if self.vars['po'].get().strip() and self.lot_id.get().strip() else None
   if p:
    self.plan_text.set(f"Locked plan | Standard: {p['standard_sample'] or 'Outside table'} | Required: {p['required_sample']} | {p['sampling_mode']}")
    t=lot_progress(p,history(ROOT/'records'))
    mismatch=(self.lot_qty.get(),self.sample_qty.get())!=(str(p['lot_quantity']),'' if p['manual_sample'] is None else str(p['manual_sample']))
    if not mismatch:
     for w in self.lot_widgets[1:]:w.configure(state='readonly')
    self.lot_line.set(f"Lot {p['lot_id']} | Qty {p['lot_quantity']} | Required {p['required_sample']} ({p['sampling_mode']})")
    self.lot_counts.set(f"Completed {t['completed']} / {p['required_sample']} | PASS {t['passed']} | FAIL {t['failed']} | Remaining {t['remaining']}")
    self.lot_extra.set(f"{t['status']} | Retest attempts {t['retests']} | Invalid attempts {t['errors']}"+(' | LOAD SAVED LOT' if mismatch else ''))
    return
   n,auto,manual,required=quantities(self.lot_qty.get(),self.sample_qty.get())
   self.plan_text.set(f'Standard: {auto if auto is not None else "Outside table"} | Required: {required} | '+('MANUAL' if manual is not None else 'AUTO')+(' | BELOW STANDARD' if auto is not None and required<auto else ''))
   self.lot_line.set(f'Lot {self.lot_id.get()} | Qty {n} | Required {required}')
   self.lot_counts.set(f'Completed 0 / {required} | PASS 0 | FAIL 0 | Remaining {required}');self.lot_extra.set('NOT STARTED')
  except Exception:
   self.plan_text.set('Enter valid lot / sample quantity; load saved lot if applicable.')
   self.lot_line.set('Lot not ready');self.lot_counts.set('Completed — | PASS — | FAIL — | Remaining —');self.lot_extra.set('NOT STARTED / CHECK SETUP')
 def repair(self):
  if self.running:return
  try:
   n=repair_records(ROOT/'records');self.refresh_lot();messagebox.showinfo(APP,f'Recovered {n} pending records; master rebuilt.')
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
   # Old TXT has no sampling data; never silently inherit other lot quantity.
   self.lot_id.set('1');self.lot_qty.set('');self.sample_qty.set('')
   self.refresh_lot()
  except Exception:messagebox.showerror(APP,'Invalid OPH-4941 production TXT or lot record.')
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
   try:values.update(validate_ranges(values))
   except DataError:self.nb.select(self.prod);raise
   values['mac']=mac(values['mac'])
   records=history(ROOT/'records')
   plan=None if values['engineering_sample'] else make_plan(values,self.lot_id.get(),self.lot_qty.get(),self.sample_qty.get())
   if plan:
    existing=find_plan(ROOT/'records',values['po'],self.lot_id.get())
    if existing and existing!=plan:raise DataError('Saved lot plan is locked. Load Saved Lot or use a new Lot ID.')
   duplicate=check_start(values,plan,records)
   if duplicate and duplicate['result']:
    if not messagebox.askyesno(APP,f"DUT already inspected: {duplicate['sn']} / {duplicate['mac']}\nPrevious result: {duplicate['latest_result']}\nRetest will not increase quantity. Continue?"):return
   if plan:
    if not existing and not messagebox.askyesno(APP,f"Create and lock inspection lot?\nPO: {plan['po']} / Lot: {plan['lot_id']}\nLot quantity: {plan['lot_quantity']} / Required: {plan['required_sample']} ({plan['sampling_mode']})\nConfirm this is the intended lot."):return
    if not existing and plan['sampling_mode']=='MANUAL' and (plan['standard_sample'] is None or plan['required_sample']<plan['standard_sample']):
     if not messagebox.askyesno(APP,'Manual quantity below standard or outside approved table. Confirm QA has approved this quantity?'):return
    values['lot_plan']=ensure_plan(ROOT/'records',plan)
   client=WebClient(values['ip'],user,password)
   self.refresh_lot()
  except Exception as e:messagebox.showerror(APP,str(e) if isinstance(e,DataError) else 'Invalid setup or record history');return
  self.running=True;self.prompt_pending=False;self.cancel.clear();self.answer.clear();self.reset_flow();self.result_text.set('RUNNING');self.result_label.configure(fg='#145486');self.release_text.set('Release: HOLD');self.release_label.configure(fg='#85550b');self.lock(True);self.nb.select(self.test);self.stage_text.set('STARTING | 0 / 12');self.progress['value']=0;self.set_action('AUTOMATIC CHECK','Starting inspection. Keep all approved fixture connections unchanged.','Starting inspection...', 'blue');self.cont.configure(text='AUTOMATIC CHECK');settings=dict(self.settings)
  def notify(k,v):
   if k=='action_end':
    with self.action_lock:
     if self.live_token==v:self.live_token=None;self.ack_token=None
   self.events.put((k,v))
  def prompt(text):
   with self.action_lock:self.live_token=text['token'];self.ack_token=None
   notify('prompt',text)
  def ack(token):
   with self.action_lock:return self.live_token==token and self.ack_token==token
  def wait(seconds):
   if self.cancel.wait(seconds):raise Abort('Operator stopped')
  def worker():
   try:
    r=Engine(client,values,settings,ethernet,prompt,notify,wait,self.cancel.is_set,ack,ready_network=ethernet).run();path=persist(ROOT/'records',r);notify('done',(r['overall'],str(path),r['rows']))
   except Exception as e:notify('done',('ERROR','Record / runtime error: '+type(e).__name__,[]))
   finally:client.close()
  threading.Thread(target=worker,daemon=True).start()
 def lock(self,on):
  for w in self.entries+self.lot_widgets+self.cfgwidgets+[self.load_lot_btn,self.direct_cb,self.sample_cb,self.import_btn,self.start_btn,self.repair_btn]:w.configure(state='disabled' if on else 'normal')
  self.stop_btn.configure(state='normal' if on else 'disabled');self.cont.configure(state='disabled')
 def set_action(self,title,text,status,color='blue'):
  bg,fg={'blue':('#e6eef8','#193f69'),'amber':('#fff1cf','#74450b'),'green':('#dff1e5','#17643b'),'red':('#fce5e5','#a12626')}[color]
  self.action_title.set(title);self.action_text.set(text);self.status.set(status);self.action_panel.configure(bg=bg,highlightbackground=fg);self.action_row.configure(bg=bg)
  for w in (self.action_heading,self.instruction,self.banner):w.configure(bg=bg,fg=fg)
 def enter_press(self,_=None):
  if not self.running:return
  if self.enter_release_id is not None:
   self.root.after_cancel(self.enter_release_id);self.enter_release_id=None
  if not self.enter_down:
   self.enter_down=True;self.continue_test()
  return 'break'
 def enter_release(self,_=None):
  if self.enter_release_id is not None:self.root.after_cancel(self.enter_release_id)
  def released():self.enter_down=False;self.enter_release_id=None
  self.enter_release_id=self.root.after(200,released)
 def continue_test(self):
  if self.prompt_pending and self.running and not self.cancel.is_set():
   with self.action_lock:
    if self.prompt_token!=self.live_token or self.live_token is None:return
    self.ack_token=self.live_token
   self.diag.log('OPERATOR_ACK',button=self.cont.cget('text'),token=self.prompt_token);self.prompt_pending=False;self.cont.configure(state='disabled',text='CHECKING DUT...');self.action_title.set('CHECKING DUT - KEEP CURRENT STATE');self.status.set('Reading Web status. Please wait...');self.update_flow()
 def stop(self):
  if self.running:self.cancel.set();self.answer.set();self.prompt_pending=False;self.cont.configure(state='disabled',text='STOPPING');self.set_action('STOPPING','Keep external power connected. Verify Battery OFF with an engineer if required.','Stopping test...', 'red')
 def refresh_instruction(self):
  self.instruction.configure(state='normal');self.instruction.delete('1.0','end');self.instruction.insert('1.0',self.action_text.get());self.instruction.configure(state='disabled');self.instruction.yview_moveto(0)
 def reset_flow(self):
  self.rows=[];self.active_stage=None;self.detail_stage=None;self.finished=False;self.follow=True
  self.flow.delete(*self.flow.get_children());self.tree.delete(*self.tree.get_children())
  for i,(stage,_) in enumerate(STAGES,1):self.flow.insert('','end',iid=stage,values=(f'{i:02d}',STAGE_LABEL.get(stage,stage),'PENDING',''),tags=('PENDING',))
  self.detail_title.set('CHECK DETAILS');self.result_text.set('NOT STARTED');self.release_text.set('Release: NOT TESTED');self.battery_text.set('Battery: UNVERIFIED');self.count_text.set('PASS 0  |  FAIL 0  |  ERROR 0')
 def select_stage(self,_=None):
  sel=self.flow.selection()
  if sel:
   self.detail_stage=sel[0]
   if self.detail_stage!=self.active_stage:self.follow=False
   self.refresh_details()
 def show_all(self):
  self.follow=False;self.detail_stage=None;self.flow.selection_remove(*self.flow.selection());self.refresh_details()
 def follow_current(self):
  self.follow=True
  if self.active_stage:self.focus_stage(self.active_stage)
 def focus_stage(self,stage):
  self.detail_stage=stage;self.flow.selection_set(stage);self.flow.see(stage);self.refresh_details()
 def refresh_details(self):
  self.tree.delete(*self.tree.get_children())
  self.detail_title.set('DETAILS: '+self.detail_stage if self.detail_stage else 'ALL CHECKS')
  for r in self.rows:
   if self.detail_stage is None or r['stage']==self.detail_stage:
    item=r['item'] if self.detail_stage else r['stage']+' / '+r['item']
    self.tree.insert('','end',values=(item,r['expected'],r['actual'],r['result']),tags=(r['result'],))
 def update_flow(self):
  done=0
  for stage,_ in STAGES:
   records=[r for r in self.rows if r['stage']==stage]
   status,actual=flow_state(stage,records,self.active_stage,self.finished)
   if stage==self.active_stage and self.prompt_pending and not self.finished:status,actual='WAIT','Auto detecting / awaiting physical action'
   values=self.flow.item(stage,'values');self.flow.item(stage,values=(values[0],STAGE_LABEL.get(stage,stage),status,actual),tags=(status,))
   if stage_completed(records) and (self.finished or stage!=self.active_stage):done+=1
  self.progress['value']=done
  self.stage_text.set(f'{done} / {len(STAGES)} completed')
  c=result_counts(self.rows);self.count_text.set(f"PASS {c['PASS']}  |  FAIL {c['FAIL']}  |  ERROR {c['ERROR']}\nSKIP {c['SKIP']}  |  INCOMPLETE {c['INCOMPLETE']}  |  RECORD {c['RECORD']}")
  self.battery_text.set('Battery: '+battery_display(self.rows))
 def drain(self):
  self.diag.pulse()
  try:
   while True:
    k,v=self.events.get_nowait()
    if k=='row':
     self.rows.append(v);self.update_flow();self.refresh_details()
    elif k=='ready_start' and not self.cancel.is_set():
     self.stage_text.set('WAITING FOR DUT | 0 / 12')
     self.set_action('WAITING FOR DUT READY','Keep all approved fixture connections unchanged. Waiting for Ethernet and valid Web / MPS status.','Checking DUT readiness (max 120 s)...','amber')
     self.cont.configure(state='disabled',text='WAITING FOR DUT...')
     self.diag.log('DUT_READY_START',timeout_sec=v['timeout_sec'])
    elif k=='ready_progress' and not self.cancel.is_set():
     self.status.set(f"{v['step']}: {v['status']} | {v['elapsed_sec']:.0f}/{v['timeout_sec']} s")
     self.diag.log('DUT_READY_PROGRESS',step=v['step'],status=v['status'],elapsed_sec=v['elapsed_sec'])
    elif k=='ready_end' and not self.cancel.is_set():
     self.status.set('DUT READY. Starting formal inspection...')
     self.diag.log('DUT_READY_COMPLETE',elapsed_sec=v['elapsed_sec'])
    elif k=='stage' and not self.cancel.is_set():
     if v in [x[0] for x in STAGES]:
      self.active_stage=v;self.update_flow()
      if self.follow:self.focus_stage(v)
      self.set_action('AUTOMATIC CHECK',dict(STAGES)[v],'Reading DUT...', 'blue');self.cont.configure(state='disabled',text='AUTOMATIC CHECK')
     else:self.set_action('AUTOMATIC CHECK',v,'Keep remaining power connected. Please wait...', 'blue')
    elif k=='prompt' and not self.cancel.is_set():
     with self.action_lock:live=self.live_token==v['token']
     if not live:continue
     self.nb.select(self.test);self.prompt_pending=True;self.prompt_token=v['token'];self.set_action('AUTO DETECTING',v['text'],'Perform action; ENTER to check.', 'amber');self.cont.configure(state='normal',text=v['button']);self.cont.focus_set();self.diag.log('PROMPT_SHOWN',stage=v['stage'],button=v['button'],token=v['token'])
     self.update_flow()
    elif k=='recovery_start' and not self.cancel.is_set():
     if self.prompt_token!=v['token']:continue
     self.prompt_pending=False;self.cont.configure(state='disabled',text='RECOVERING WEB...')
     self.set_action('AUTO RECOVERY',v['reason']+'\nKeep current physical connections. Please wait.',f"Recovery {v['attempt']}/{v['maximum']} | Ping DUT...",'amber')
     self.diag.log('RECOVERY_START',stage=v['stage'],attempt=v['attempt'],reason=v['reason'])
    elif k=='recovery_progress' and not self.cancel.is_set():
     if self.prompt_token==v['token']:
      self.status.set(f"Recovery {v['attempt']}/{v['maximum']} | {v['step']}: {v['status']}")
      self.diag.log('RECOVERY_PROGRESS',step=v['step'],status=v['status'])
    elif k=='recovery_end' and not self.cancel.is_set():
     if self.prompt_token==v['token']:
      self.set_action('AUTO DETECTING',v['text'],'Reconnected. Waiting for fresh status...', 'amber')
      if not v['manual']:
       self.prompt_pending=True;self.cont.configure(state='normal',text=v['button']);self.cont.focus_set()
      else:self.cont.configure(state='disabled',text='CHECKING DUT...')
      self.diag.log('RECOVERY_END',stage=v['stage'],attempt=v['attempt'])
    elif k=='action_end':
     if self.prompt_token==v:
      self.prompt_pending=False;self.prompt_token=None;self.cont.configure(state='disabled',text='AUTOMATIC CHECK')
    elif k=='action_check' and not self.cancel.is_set():
     if self.prompt_token==v:self.prompt_pending=False;self.cont.configure(state='disabled',text='CHECKING DUT...')
    elif k=='reminder' and not self.cancel.is_set() and self.prompt_pending and self.prompt_token==v['token']:
     self.status.set(f"Still waiting ({v['seconds']} s). ENTER to check.")
     self.diag.log('OPERATOR_WAIT_REMINDER',stage=v['stage'],button=v['button'],seconds=v['seconds'])
    elif k=='poll' and not self.cancel.is_set():self.status.set(v)
    elif k=='done':
     result,path,rows=v;self.running=False;self.prompt_pending=False;self.lock(False);self.cont.configure(text='TEST ENDED');self.last_dir=path;self.diag.log('TEST_COMPLETE',result=result);self.refresh_lot()
     self.rows=rows;self.finished=True;self.active_stage=None;self.follow=False;self.update_flow();self.refresh_details()
     functional,release=display_results(rows,result)
     self.result_text.set(functional);self.result_label.configure(fg='#17643b' if functional=='PASS' else '#a12626' if functional in ('FAIL','ERROR') else '#85550b')
     self.release_text.set('Release: '+release);self.release_label.configure(fg='#17643b' if result=='PASS' else '#a12626')
     bad=[r for r in rows if r['result'] in ('FAIL','ERROR','INCOMPLETE','SKIP') and r['item']!='Engineering sample mode']
     if result=='PASS':message='Results saved. Open Records to review the summary and detail.'
     elif bad:
      first=bad[0];message=f"{first['stage']} / {first['item']}: {first['actual']} (Expected: {first['expected']})"
      if len(bad)>1:message+=f" | +{len(bad)-1} more; see All checks."
      message+=' | Do not release DUT.'
      if any(r['item']=='Battery safety' for r in rows):message+=' Keep external power connected; contact engineering.'
     elif rows:message='Engineering sample only. All functional results recorded; do not release DUT.'
     else:message=path
     self.set_action('TEST ENDED',message,'Record result: '+result,'green' if result=='PASS' else 'red' if functional in ('FAIL','ERROR') else 'amber')
     if bad:
      if bad[0]['stage'] in [x[0] for x in STAGES]:self.focus_stage(bad[0]['stage'])
      else:self.show_all()
     else:self.show_all()
  except queue.Empty:pass
  self.drain_id=self.root.after(100,self.drain)
 def open_records(self):
  p=ROOT/'records';p.mkdir(exist_ok=True)
  if hasattr(os,'startfile'):os.startfile(str(p))
  else:messagebox.showinfo(APP,str(p))
 def close(self):
  if self.running:messagebox.showwarning(APP,'Stop and wait for records before closing.');return
  self.root.after_cancel(self.drain_id);
  if self.enter_release_id is not None:self.root.after_cancel(self.enter_release_id)
  if self.lot_refresh_id is not None:self.root.after_cancel(self.lot_refresh_id)
  self.diag.shutdown();self.station_lock.close();self.root.destroy()
if __name__=='__main__':
 root=tk.Tk()
 try:App(root)
 except Exception as e:
  messagebox.showerror(APP,str(e) if isinstance(e,DataError) else 'Startup failed: '+type(e).__name__);root.destroy()
 else:root.mainloop()
