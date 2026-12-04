"""Native studio controls and a seekable overview of the saved audio tracks."""
import math
import tkinter as tk
import wave
from array import array
from functools import lru_cache
from tkinter import ttk
from tkinter.font import families

from store import clock

BG = "#0c0c0d"
PANEL = "#131416"
EDGE = "#313336"
TEXT = "#f1f1ef"
MUTED = "#a4a6a9"
CYAN = "#8edcf2"
AMBER = "#efbf80"
COLORS = {"microfone": CYAN, "chamada": AMBER, "arquivo": CYAN}
LABELS = {"microfone": "Microfone", "chamada": "Chamada", "arquivo": "Arquivo"}


def theme(root):
    available = set(families(root))
    face = "Inter" if "Inter" in available else "Segoe UI"
    mono = "IBM Plex Mono" if "IBM Plex Mono" in available else "Consolas"
    for key, val in {"*Text.background": PANEL, "*Text.foreground": TEXT,
                     "*Text.insertBackground": TEXT, "*Text.selectBackground": "#354952",
                     "*TCombobox*Listbox.background": PANEL, "*TCombobox*Listbox.foreground": TEXT}.items():
        root.option_add(key,val)
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", font=(face,10), background=BG, foreground=TEXT,
                fieldbackground=PANEL, bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE,
                selectbackground="#2a363a", selectforeground=TEXT, troughcolor=BG)
    s.configure("TFrame",background=BG)
    s.configure("TLabel",background=BG,foreground=TEXT)
    s.configure("Title.TLabel",font=(face,23,"bold"))
    s.configure("Small.TLabel",foreground=MUTED)
    s.configure("Mono.TLabel",font=(mono,9),foreground=MUTED)
    s.configure("Clock.TLabel",font=(mono,24),foreground=TEXT)
    s.configure("TButton",padding=(11,7),background=PANEL,borderwidth=1,relief="flat",
                focusthickness=1,focuscolor=CYAN)
    s.map("TButton",background=[("pressed","#34373a"),("active","#27292b")],
          foreground=[("disabled","#747679")])
    s.configure("Accent.TButton",background=TEXT,foreground=BG,bordercolor=TEXT,lightcolor=TEXT,darkcolor=TEXT)
    s.map("Accent.TButton",background=[("disabled","#5c6062"),("active","#cde5ec")],
          foreground=[("disabled",BG),("!disabled",BG)])
    s.configure("Treeview",background=BG,fieldbackground=BG,borderwidth=0,
                rowheight=33,foreground=TEXT)
    s.map("Treeview",background=[("selected","#263235")],foreground=[("selected","#ffffff")])
    s.configure("Treeview.Heading",font=(mono,9),background=PANEL,foreground=MUTED,padding=(6,5),
                relief="flat",borderwidth=0)
    s.configure("TNotebook",padding=0,borderwidth=0,tabmargins=(0,0,0,0),background=BG)
    s.configure("TNotebook.Tab",background=BG,foreground=MUTED,padding=(15,7),borderwidth=0)
    s.layout("TNotebook.Tab",[("Notebook.padding",{"sticky":"nswe","children":[("Notebook.label",{"sticky":"nswe"})]})])
    s.map("TNotebook.Tab",background=[("selected","#25272a")],foreground=[("selected",TEXT)])
    s.configure("TCheckbutton",background=BG,foreground=TEXT,indicatorbackground=PANEL)
    s.map("TCheckbutton",background=[("active",PANEL)],indicatorbackground=[("selected",CYAN)])
    for key in ("TEntry","TCombobox"):
        s.configure(key,padding=6,fieldbackground=PANEL,foreground=TEXT,arrowcolor=TEXT,insertcolor=TEXT)
        s.map(key,fieldbackground=[("disabled",BG),("readonly",PANEL)],
              foreground=[("disabled",MUTED),("readonly",TEXT)])
    for name in ("Vertical.TScrollbar","Horizontal.TScrollbar"):
        s.configure(name,background="#383a3d",arrowcolor=MUTED,borderwidth=0,arrowsize=10)
    return face,mono


class MeetingShelf(ttk.Frame):
    def __init__(self,parent,face,mono,select):
        super().__init__(parent)
        self.face,self.mono,self.select=face,mono,select
        self.canvas=tk.Canvas(self,bg=BG,bd=0,highlightthickness=0)
        self.canvas.pack(fill="both",expand=True)
        self.inner=tk.Frame(self.canvas,bg=BG)
        self.window=self.canvas.create_window(0,0,anchor="nw",window=self.inner)
        self.inner.bind("<Configure>",lambda _:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.window,width=e.width))
        self.canvas.bind("<MouseWheel>",self.scroll)

    def scroll(self,event):
        if self.inner.winfo_reqheight()>self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(event.delta/120)*3,"units")

    def show(self,meetings,active):
        for child in self.inner.winfo_children():
            child.destroy()
        for m in meetings:
            chosen=m["id"]==active
            bg="#1a2022" if chosen else BG
            tile=tk.Frame(self.inner,bg=bg,padx=0,pady=6,takefocus=1,highlightthickness=1,
                          highlightbackground=bg,highlightcolor=CYAN,cursor="hand2")
            tile.pack(fill="x",pady=(0,3))
            stripe=tk.Frame(tile,width=2,bg=CYAN if chosen else bg)
            stripe.pack(side="left",fill="y")
            words=tk.Frame(tile,bg=bg,padx=8)
            words.pack(fill="x")
            name=tk.Label(words,text=m["title"],wraplength=165,justify="left",anchor="w",bg=bg,fg=TEXT,
                          font=(self.face,10,"bold" if chosen else "normal"))
            name.pack(fill="x")
            stamp=m["created"][8:10]+"/"+m["created"][5:7]+"   "+m["created"][11:16]
            date=tk.Label(words,text=stamp,anchor="w",bg=bg,fg=MUTED,font=(self.mono,8))
            date.pack(fill="x")
            for w in (tile,stripe,words,name,date):
                w.bind("<Button-1>",lambda _,mid=m["id"]:self.select(mid))
                w.bind("<MouseWheel>",self.scroll)
            tile.bind("<Return>",lambda _,mid=m["id"]:self.select(mid))
            tile.bind("<FocusIn>",lambda _,w=tile:self.reveal(w))

    def reveal(self,tile):
        height=max(1,self.inner.winfo_height())
        y=tile.winfo_y()
        top=self.canvas.canvasy(0)
        if y<top or y+tile.winfo_height()>top+self.canvas.winfo_height():
            self.canvas.yview_moveto(y/height)


def symbol(parent):
    canvas=tk.Canvas(parent,width=32,height=29,background=BG,highlightthickness=0)
    for coords,color in [((2,15,8,20,13,4,17,24,22,10,30,14),TEXT),
                         ((2,15,9,12,14,22,20,4,25,15,30,14),CYAN)]:
        canvas.create_line(*coords,fill=color,width=1.5,joinstyle="round")
    return canvas


@lru_cache(maxsize=32)
def envelope(path, size, modified):
    peaks=[]
    with wave.open(str(path),"rb") as src:
        if src.getsampwidth()!=2 or not src.getnframes():
            return ()
        frames=src.getnframes()
        for n in range(320):
            src.setpos(min(frames-1,round(n*frames/320)))
            values=array("h",src.readframes(min(960,max(1,frames//320))))
            rms=math.sqrt(sum(v*v for v in values)/max(1,len(values)))/32768
            peaks.append(max(0,min(1,(20*math.log10(max(.00001,rms))+55)/51)))
    return tuple(peaks)


class TrackMap(tk.Canvas):
    def __init__(self,parent,folder,rows,duration,mono,on_seek):
        self.tracks=[]
        for key in LABELS:
            file=folder/(key+".wav")
            if file.is_file():
                try:
                    stat=file.stat()
                    peaks=envelope(file,stat.st_size,stat.st_mtime_ns)
                except (OSError,EOFError,wave.Error):
                    peaks=()
            else:
                peaks=()
            if peaks or any(r["track"]==key for r in rows):
                self.tracks.append((key,peaks))
        self.duration=max(.001,duration,max((r["end"] for r in rows),default=0))
        self.mono,self.on_seek=mono,on_seek
        self.cursor_at=None
        super().__init__(parent,height=29*len(self.tracks)+25,bg=PANEL,bd=0,
                         highlightthickness=1,highlightbackground=EDGE,cursor="hand2")
        self.bind("<Configure>",lambda _:self.draw())
        self.bind("<Button-1>",self.seek)

    def seek(self,event):
        if not self.tracks: return
        index=max(0,min(len(self.tracks)-1,int(event.y/29)))
        portion=max(0,min(1,(event.x-94)/max(1,self.winfo_width()-109)))
        self.on_seek(portion*self.duration,self.tracks[index][0])

    def mark(self,seconds):
        self.cursor_at=seconds
        self.draw()

    def draw(self):
        self.delete("all")
        left,right=94,max(95,self.winfo_width()-15)
        floor=len(self.tracks)*29
        for i in range(5):
            x=left+(right-left)*i/4
            self.create_line(x,4,x,floor,fill="#2a2b2d",dash=(2,4))
            self.create_text(x,floor+10,text=clock(self.duration*i/4),anchor=("w" if i==0 else "e" if i==4 else "center"),
                             fill=MUTED,font=(self.mono,8))
        for i,(name,peaks) in enumerate(self.tracks):
            y=15+29*i
            self.create_text(13,y,text=LABELS[name],anchor="w",fill=COLORS[name],font=(self.mono,9))
            self.create_line(left,y,right,y,fill=EDGE)
            for j,v in enumerate(peaks):
                if v>.02:
                    x=left+(right-left)*j/len(peaks)
                    self.create_line(x,y-max(1,v*12),x,y+max(1,v*12),fill=COLORS[name])
        if self.cursor_at is not None:
            x=left+(right-left)*min(1,self.cursor_at/self.duration)
            self.create_line(x,2,x,floor+2,fill=TEXT,width=2)
