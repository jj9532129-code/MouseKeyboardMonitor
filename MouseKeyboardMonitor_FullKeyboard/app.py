import os
import sys
import sqlite3
import threading
import traceback
import tkinter as tk
from tkinter import ttk, messagebox
from collections import Counter
from pathlib import Path

import pystray
from PIL import Image, ImageDraw
from pynput import keyboard, mouse

APP_NAME = "MouseKeyboardMonitor"
APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / APP_NAME
DB_PATH = APP_DIR / "statistics.db"
AUTOSTART_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "Microsoft/Windows/Start Menu/Programs/Startup"
STARTUP_VBS = AUTOSTART_DIR / f"{APP_NAME}.vbs"

# half-key grid coordinates; all Tk grid positions are converted to integer columns.
LAYOUT = [
[("ESC","esc",0,1),("F1","f1",2,1),("F2","f2",3,1),("F3","f3",4,1),("F4","f4",5,1),("F5","f5",7,1),("F6","f6",8,1),("F7","f7",9,1),("F8","f8",10,1),("F9","f9",12,1),("F10","f10",13,1),("F11","f11",14,1),("F12","f12",15,1),("PRT","print_screen",17,1),("SCR","scroll_lock",18,1),("PAU","pause",19,1)],
[("`","`",0,1),("1","1",1,1),("2","2",2,1),("3","3",3,1),("4","4",4,1),("5","5",5,1),("6","6",6,1),("7","7",7,1),("8","8",8,1),("9","9",9,1),("0","0",10,1),("-","-",11,1),("=","=",12,1),("BACK","backspace",13,2),("INS","insert",17,1),("HOME","home",18,1),("PGUP","page_up",19,1),("NUM","num_lock",21,1),("/","num_divide",22,1),("*","num_multiply",23,1),("-","num_subtract",24,1)],
[("TAB","tab",0,1.5),("Q","q",1.5,1),("W","w",2.5,1),("E","e",3.5,1),("R","r",4.5,1),("T","t",5.5,1),("Y","y",6.5,1),("U","u",7.5,1),("I","i",8.5,1),("O","o",9.5,1),("P","p",10.5,1),("[","[",11.5,1),("]","]",12.5,1),("\\","\\",13.5,1.5),("DEL","delete",17,1),("END","end",18,1),("PGDN","page_down",19,1),("7","num7",21,1),("8","num8",22,1),("9","num9",23,1),("+","num_add",24,1)],
[("CAPS","caps_lock",0,1.8),("A","a",1.8,1),("S","s",2.8,1),("D","d",3.8,1),("F","f",4.8,1),("G","g",5.8,1),("H","h",6.8,1),("J","j",7.8,1),("K","k",8.8,1),("L","l",9.8,1),(";",";",10.8,1),("'","'",11.8,1),("ENTER","enter",12.8,2.2),("4","num4",21,1),("5","num5",22,1),("6","num6",23,1)],
[("SHIFT","shift",0,2.3),("Z","z",2.3,1),("X","x",3.3,1),("C","c",4.3,1),("V","v",5.3,1),("B","b",6.3,1),("N","n",7.3,1),("M","m",8.3,1),(",",",",9.3,1),(".", ".",10.3,1),("/","/",11.3,1),("SHIFT","shift_r",12.3,2.7),("↑","up",18,1),("1","num1",21,1),("2","num2",22,1),("3","num3",23,1),("ENT","num_enter",24,1)],
[("CTRL","ctrl",0,1.5),("WIN","cmd",1.5,1.2),("ALT","alt",2.7,1.2),("SPACE","space",3.9,6),("ALT","alt_r",9.9,1.2),("CTRL","ctrl_r",12.1,1.5),("←","left",17,1),("↓","down",18,1),("→","right",19,1),("0","num0",21,2),(".","num_decimal",23,1)]
]

SPECIAL = {
 keyboard.Key.esc:"esc", keyboard.Key.tab:"tab", keyboard.Key.caps_lock:"caps_lock",
 keyboard.Key.shift:"shift", keyboard.Key.shift_r:"shift_r", keyboard.Key.ctrl:"ctrl", keyboard.Key.ctrl_r:"ctrl_r",
 keyboard.Key.alt:"alt", keyboard.Key.alt_r:"alt_r", keyboard.Key.cmd:"cmd", keyboard.Key.cmd_r:"cmd",
 keyboard.Key.space:"space", keyboard.Key.enter:"enter", keyboard.Key.backspace:"backspace",
 keyboard.Key.delete:"delete", keyboard.Key.insert:"insert", keyboard.Key.home:"home", keyboard.Key.end:"end",
 keyboard.Key.page_up:"page_up", keyboard.Key.page_down:"page_down", keyboard.Key.left:"left",
 keyboard.Key.right:"right", keyboard.Key.up:"up", keyboard.Key.down:"down",
 keyboard.Key.print_screen:"print_screen", keyboard.Key.scroll_lock:"scroll_lock",
 keyboard.Key.pause:"pause", keyboard.Key.num_lock:"num_lock",
 **{getattr(keyboard.Key, f"f{i}"): f"f{i}" for i in range(1,13)}
}

class StatsStore:
    """SQLite-backed cumulative counters; only a small in-memory pending delta is kept."""
    def __init__(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        self.db.commit()
        self.lock = threading.Lock()
        self.pending = Counter()
        self.cache = Counter(dict(self.db.execute("SELECT name,value FROM counters").fetchall()))
        self.dirty = False

    def add(self, name, amount=1):
        with self.lock:
            self.pending[name] += amount
            self.cache[name] += amount
            self.dirty = True
            # Batch commits: avoid writing to disk for every key-down event.
            if len(self.pending) >= 64:
                self.flush_locked()

    def get(self, name):
        with self.lock:
            return self.cache.get(name, 0)

    def snapshot(self):
        with self.lock:
            return self.cache.copy()

    def flush_locked(self):
        if not self.pending:
            return
        self.db.executemany(
            "INSERT INTO counters(name,value) VALUES(?,?) "
            "ON CONFLICT(name) DO UPDATE SET value=value+excluded.value",
            list(self.pending.items())
        )
        self.db.commit()
        self.pending.clear()
        self.dirty = False

    def flush(self):
        with self.lock:
            self.flush_locked()

    def reset(self):
        with self.lock:
            self.db.execute("DELETE FROM counters")
            self.db.commit()
            self.pending.clear()
            self.cache.clear()

    def close(self):
        with self.lock:
            self.flush_locked()
            self.db.close()

class App:
 def __init__(self):
  self.lock=threading.RLock()
  self.store=StatsStore()
  self.last="—";self.x=self.y=0;self.last_mouse="—";self.event="程序已启动"
  self.errors=[];self.widgets={};self.running=True;self._closing=False
  self.root=None;self.tray=None;self.kl=None;self.ml=None
  self.resize_after=None

 def kid(self,k):
  if k in SPECIAL:return SPECIAL[k]
  if isinstance(k,keyboard.KeyCode):
   if k.char:return k.char.lower()
   vk=getattr(k,"vk",None)
   if vk is not None:
    return {96:"num0",97:"num1",98:"num2",99:"num3",100:"num4",101:"num5",102:"num6",103:"num7",104:"num8",105:"num9",106:"num_multiply",107:"num_add",109:"num_subtract",110:"num_decimal",111:"num_divide"}.get(vk,f"vk_{vk}")
  return str(k).replace("Key.","").lower()

 def on_key(self,k):
  try:
   n=self.kid(k);self.store.add("key:"+n)
   self.store.add("keyboard_total")
   with self.lock:self.last=n.upper();self.event="键盘："+n.upper()
  except Exception as e:self.err("键盘回调",e)

 def err(self,who,e):
  with self.lock:self.errors.append(f"{who}: {type(e).__name__}: {e}");self.errors=self.errors[-4:]

 def on_move(self,x,y):
  with self.lock:self.x=int(x);self.y=int(y);self.event=f"鼠标移动：{int(x)},{int(y)}"
 def on_click(self,x,y,b,p):
  if not p:return
  key={mouse.Button.left:"mouse_left",mouse.Button.right:"mouse_right",mouse.Button.middle:"mouse_middle"}.get(b)
  if key:
   self.store.add(key)
   with self.lock:self.last_mouse={mouse.Button.left:"左键",mouse.Button.right:"右键",mouse.Button.middle:"中键"}[b];self.event="鼠标："+self.last_mouse
 def on_scroll(self,x,y,dx,dy):
  self.store.add("mouse_wheel")
  with self.lock:self.last_mouse="滚轮上滚" if dy>0 else "滚轮下滚";self.event="鼠标："+self.last_mouse

 def add_key(self,parent,label,kid,col,row,span=1):
  gc=int(round(col*2));gs=max(1,int(round(span*2)))
  f=tk.Frame(parent,bg="#e9eef5",highlightthickness=1,highlightbackground="#c8d2de")
  f.grid(row=row,column=gc,columnspan=gs,padx=1,pady=2,sticky="nsew")
  f.configure(height=46);f.grid_propagate(False)
  a=tk.Label(f,text=label,bg="#e9eef5",fg="#31445a",font=("Segoe UI",8,"bold"));a.pack(anchor="w",padx=4,pady=(3,0))
  b=tk.Label(f,text="0",bg="#e9eef5",fg="#607286",font=("Segoe UI",10,"bold"));b.pack(side="bottom",anchor="e",padx=4,pady=(0,3))
  self.widgets[kid]=(f,a,b)

 def build_keys(self,parent):
  for c in range(52):parent.grid_columnconfigure(c,weight=1,uniform="key")
  for r,row in enumerate(LAYOUT):
   for label,kid,col,span in row:self.add_key(parent,label,kid,col,r,span)

 def set_autostart(self,enabled):
  AUTOSTART_DIR.mkdir(parents=True,exist_ok=True)
  if enabled:
   exe=sys.executable
   if getattr(sys,"frozen",False):
    target=f'"{exe}"'
   else:
    target=f'"{exe}" "{Path(__file__).resolve()}"'
   # VBS launches minimized and avoids a console window.
   escaped_target = target.replace('"', '""')
   vbs=f'Set WshShell = CreateObject("WScript.Shell")\\nWshShell.Run "{escaped_target}", 0, False\\n' 
   STARTUP_VBS.write_text(vbs,encoding="utf-8")
  else:
   try:STARTUP_VBS.unlink()
   except FileNotFoundError:pass
  self.autostart_var.set(bool(enabled))

 def is_autostart(self):return STARTUP_VBS.exists()

 def icon_image(self):
  im=Image.new("RGB",(64,64),(35,55,75));d=ImageDraw.Draw(im)
  d.rounded_rectangle((12,6,52,58),radius=9,fill="white")
  d.line((32,12,32,25),fill="#2878be",width=3)
  return im

 def show(self,icon=None,item=None):
  if self.root:self.root.after(0,lambda:(self.root.deiconify(),self.root.lift()))
 def hide(self):self.root.withdraw()

 def reset(self,icon=None,item=None):
  if messagebox.askyesno("确认清零","确定清零所有累计统计吗？此操作不可撤销。"):
   self.store.reset()
   with self.lock:self.event="累计统计已清零"

 def quit(self,icon=None,item=None):
  if self._closing:return
  self._closing=True;self.running=False
  try:
   if self.kl:self.kl.stop()
   if self.ml:self.ml.stop()
   self.store.flush()
   if self.tray:self.tray.stop()
  except Exception:pass
  try:self.store.close()
  except Exception:pass
  if self.root:self.root.after(0,self.root.destroy)

 def refresh(self):
  if not self.running:return
  snap=self.store.snapshot()
  with self.lock:
   last=self.last;x,y=self.x,self.y;lm=self.last_mouse;ev=self.event;errs=list(self.errors)
  total=snap.get("keyboard_total",0)
  ml=snap.get("mouse_left",0);mr=snap.get("mouse_right",0);mm=snap.get("mouse_middle",0);mw=snap.get("mouse_wheel",0)
  self.summary.set(f"键盘累计：{total:,} 次    最近按键：{last}")
  self.mouseinfo.set(f"鼠标坐标：X={x}  Y={y}    左键 {ml:,}  右键 {mr:,}  中键 {mm:,}  滚轮 {mw:,}    最近操作：{lm}")
  self.eventinfo.set("最近事件："+ev)
  self.errorinfo.set("监听错误："+("；".join(errs) if errs else "无"))
  for kid,(f,a,b) in self.widgets.items():
   n=snap.get("key:"+kid,0);bg="#d9f0df" if n else "#e9eef5"
   f.configure(bg=bg);a.configure(bg=bg);b.configure(bg=bg,fg="#176b35" if n else "#607286");b.configure(text=f"{n:,}")
  self.root.after(250,self.refresh)

 def run(self):
  self.root=tk.Tk();self.root.title("鼠标键盘实时监控")
  self.root.geometry("1280x600");self.root.minsize(1000,500)
  self.root.configure(bg="#f4f6f9")
  style=ttk.Style()
  try:style.theme_use("clam")
  except Exception:pass
  style.configure("TFrame",background="#f4f6f9")
  style.configure("TLabelframe",background="#f4f6f9")
  style.configure("TLabelframe.Label",font=("Microsoft YaHei UI",9,"bold"),background="#f4f6f9",foreground="#34465a")
  outer=ttk.Frame(self.root,padding=14);outer.pack(fill="both",expand=True)
  header=ttk.Frame(outer);header.pack(fill="x")
  ttk.Label(header,text="鼠标 & 键盘实时监控",font=("Microsoft YaHei UI",16,"bold")).pack(side="left")
  self.summary=tk.StringVar();self.mouseinfo=tk.StringVar();self.eventinfo=tk.StringVar();self.errorinfo=tk.StringVar()
  stats=ttk.Frame(outer);stats.pack(fill="x",pady=(8,5))
  for v in (self.summary,self.mouseinfo,self.eventinfo):ttk.Label(stats,textvariable=v,font=("Microsoft YaHei UI",10)).pack(anchor="w",pady=2)
  box=ttk.LabelFrame(outer,text="全键盘累计使用次数",padding=7);box.pack(fill="both",expand=True,pady=8)
  self.build_keys(box)
  controls=ttk.Frame(outer);controls.pack(fill="x",pady=(2,4))
  self.autostart_var=tk.BooleanVar(value=self.is_autostart())
  ttk.Checkbutton(controls,text="开机自动启动",variable=self.autostart_var,
                  command=lambda:self.set_autostart(self.autostart_var.get())).pack(side="left")
  ttk.Button(controls,text="立即保存",command=self.store.flush).pack(side="right",padx=4)
  ttk.Button(controls,text="清零统计",command=self.reset).pack(side="right",padx=4)
  ttk.Label(outer,text="灰色：尚未使用    浅绿色：已有记录    数据保存在本机 AppData，退出程序不会清零。").pack(anchor="w")
  ttk.Label(outer,textvariable=self.errorinfo,foreground="#a33").pack(anchor="w")
  self.root.protocol("WM_DELETE_WINDOW",self.hide)
  # Debounce resize-driven redraw/update work for smoother window resizing.
  self.root.bind("<Configure>",self.on_configure)
  self.kl=keyboard.Listener(on_press=self.on_key);self.kl.start()
  self.ml=mouse.Listener(on_move=self.on_move,on_click=self.on_click,on_scroll=self.on_scroll);self.ml.start()
  menu=pystray.Menu(pystray.MenuItem("打开监控窗口",self.show,default=True),
   pystray.MenuItem("立即保存",lambda i,item:self.store.flush()),
   pystray.MenuItem("重置统计",self.reset),pystray.MenuItem("退出",self.quit))
  self.tray=pystray.Icon(APP_NAME,self.icon_image(),"鼠标键盘监控",menu)
  threading.Thread(target=self.tray.run,daemon=True).start()
  self.refresh();self.root.mainloop()

 def on_configure(self,event):
  # Layout is grid-weight based; no expensive rebuilding on resize.
  # Debounced callback reserved for future adaptive layout work.
  if event.widget is not self.root:return
  if self.resize_after:
   try:self.root.after_cancel(self.resize_after)
   except Exception:pass
  self.resize_after=self.root.after(120,lambda:None)

if __name__=="__main__":
 try:App().run()
 except Exception:
  APP_DIR.mkdir(parents=True,exist_ok=True)
  (APP_DIR/"MouseKeyboardMonitor_error.txt").write_text(traceback.format_exc(),encoding="utf-8")
  try:messagebox.showerror("启动失败",f"程序启动失败，错误日志位于：{APP_DIR}")
  except Exception:pass
