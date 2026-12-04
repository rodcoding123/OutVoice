import io
import json
import msvcrt
import os
import subprocess
import threading
import time
import tkinter as tk
import wave
import winsound
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from store import Library, ROOT, clock
from paths import PYTHON
from model_setup import ModelSetup
from excerpts import SummaryJob

from studio import BG as PAPER, PANEL, TEXT as INK, MUTED, EDGE, CYAN, AMBER, theme, symbol, TrackMap, MeetingShelf
STATES = {"pronta": "Pronta", "gravando": "Gravando", "processando": "Processando",
          "importando": "Importando", "interrompida": "Interrompida", "erro": "Requer atenção", "salva": "Áudio salvo"}
LANGS = {"Português": "pt", "Detectar automaticamente": "auto", "English": "en", "Español": "es"}


def button(parent, title, command, primary=False):
    return ttk.Button(parent, text=title, command=command, style="Accent.TButton" if primary else "TButton")


def modal(parent, title):
    window = tk.Toplevel(parent, bg=PAPER)
    window.title(title)
    window.transient(parent)
    window.resizable(False, False)
    window.grab_set()
    window.geometry(f"+{parent.winfo_rootx()+80}+{parent.winfo_rooty()+90}")
    window.bind("<Escape>", lambda _: window.destroy())
    return window


class NameDialog(simpledialog.Dialog):
    def __init__(self,parent,title,question,initial):
        self.question,self.initial=question,initial
        super().__init__(parent,title)

    def body(self,parent):
        self.configure(bg=PAPER)
        parent.configure(bg=PAPER,padx=14,pady=12)
        ttk.Label(parent,text=self.question,font=("Segoe UI",13,"bold")).pack(anchor="w",pady=(0,9))
        self.entry=ttk.Entry(parent,width=38)
        self.entry.pack(fill="x")
        self.entry.insert(0,self.initial)
        self.entry.selection_range(0,"end")
        return self.entry

    def buttonbox(self):
        box=ttk.Frame(self,padding=(18,0,18,15))
        box.pack(fill="x")
        button(box,"Salvar nome",self.ok,True).pack(side="right")
        button(box,"Cancelar",self.cancel).pack(side="right",padx=5)
        self.bind("<Return>",self.ok)
        self.bind("<Escape>",self.cancel)

    def validate(self):
        return 0<len(self.entry.get().strip())<=100

    def apply(self):
        self.result=self.entry.get().strip()


def ask_name(parent,title,question,initial):
    return NameDialog(parent,title,question,initial).result


def evidence_table(parent, columns, headings, widths):
    host = ttk.Frame(parent)
    host.pack(fill="both", expand=True)
    tree = ttk.Treeview(host, columns=columns, show="headings", selectmode="browse")
    for col, title, width in zip(columns, headings, widths):
        tree.heading(col, text=title, anchor="w")
        tree.column(col, width=width, minwidth=50, stretch=col == columns[-1])
    vertical = ttk.Scrollbar(host, command=tree.yview)
    horizontal = ttk.Scrollbar(host, orient="horizontal", command=tree.xview)
    def show_scroll(bar,first,last):
        bar.set(first,last)
        if float(first)<=0 and float(last)>=1:
            bar.grid_remove()
        else:
            bar.grid()
    tree.configure(yscrollcommand=lambda a,b:show_scroll(vertical,a,b),
                   xscrollcommand=lambda a,b:show_scroll(horizontal,a,b))
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    host.rowconfigure(0, weight=1)
    host.columnconfigure(0, weight=1)
    return tree


class App:
    def __init__(self, root, library):
        self.root, self.library = root, library
        self.current = self.active = self.recorder = self.worker = None
        self.model_setup = ModelSetup()
        self.summary_job = SummaryJob(library, self.model_setup.root)
        self.items, self.data, self.voice_rows = [], {}, {}
        self.play_lock = threading.Lock()
        root.title("OutVoice · Reuniões")
        root.geometry("1180x760")
        root.minsize(880, 650)
        root.configure(bg=PAPER)
        self.font,self.mono=theme(root)
        self.only_pending=False
        self.map=None
        top=ttk.Frame(root,padding=(22,11))
        top.pack(fill="x")
        symbol(top).pack(side="left")
        tk.Label(top,text="OutVoice",font=(self.font,17,"bold"),fg=INK,bg=PAPER).pack(side="left",padx=(8,0))
        self.record_btn=button(top,"Nova gravação",self.new_record,True)
        self.record_btn.pack(side="right")
        self.import_btn=button(top,"Importar áudio ou vídeo",self.new_import)
        self.import_btn.pack(side="right",padx=(0,9))
        tk.Frame(root,height=1,bg=EDGE).pack(fill="x")
        content=ttk.Frame(root)
        content.pack(fill="both",expand=True)
        self.sidebar=ttk.Frame(content,width=223,padding=(15,22,13,16))
        self.sidebar.pack(side="left",fill="y")
        self.sidebar.pack_propagate(False)
        ttk.Label(self.sidebar,text="Biblioteca",font=(self.font,13,"bold")).pack(anchor="w",pady=(0,15))
        self.group_choices = [None, ""]
        self.group_filter = ttk.Combobox(self.sidebar, state="readonly")
        self.group_filter.pack(fill="x", pady=(0, 8))
        self.group_filter.bind("<<ComboboxSelected>>", lambda _: self.show_shelf())
        self.shelf=MeetingShelf(self.sidebar,self.font,self.mono,self.select_meeting)
        self.shelf.pack(fill="both",expand=True)
        button(self.sidebar,"Conectar IA via MCP",self.connection).pack(anchor="w",pady=(12,0))
        button(self.sidebar,"Configurações",self.show_models).pack(anchor="w",pady=(6,0))
        tk.Frame(content,width=1,bg=EDGE).pack(side="left",fill="y")
        self.body=ttk.Frame(content,padding=(24,19,24,12))
        self.body.pack(side="left",fill="both",expand=True)
        self.reload()
        model_state = self.model_setup.status()
        if not model_state["ready"] or library.summary_enabled() and not model_state["summary"]["installed"]:
            root.after_idle(self.show_models)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(700,self.poll)

    def reload(self, select=None):
        self.items = self.library.meetings(limit=-1)
        self.current = select or self.current or (self.items[0]["id"] if self.items else None)
        index = self.group_filter.current()
        group = self.group_choices[index] if index >= 0 else None
        names = sorted({m["conversation_group"] for m in self.items if m["conversation_group"]}, key=str.casefold)
        self.group_choices = [None, "", *names]
        self.group_filter.configure(values=["Todos os grupos", "Sem grupo", *names])
        self.group_filter.current(self.group_choices.index(group) if group in self.group_choices else 0)
        self.show_shelf()
        self.render()

    def show_shelf(self):
        group = self.group_choices[self.group_filter.current()]
        visible = self.items if group is None else [m for m in self.items if m["conversation_group"] == group]
        self.shelf.show(visible, self.current)

    def select_meeting(self, mid):
        self.only_pending = False
        self.current = mid
        self.show_shelf()
        self.render()

    def edit_group(self, meeting):
        name = simpledialog.askstring("Grupo da reunião", "Nome do grupo. Deixe em branco para remover.",
                                      initialvalue=meeting["conversation_group"], parent=self.root)
        if name is None:
            return
        try:
            self.library.set_group(meeting["id"], name)
        except ValueError as exc:
            messagebox.showerror("Grupo da reunião", str(exc), parent=self.root)
            return
        self.reload(meeting["id"])

    def render(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.data, self.voice_rows, self.voice_samples = {}, {}, {}
        self.status_label = self.map = self.live_meters = None
        self.record_btn.configure(text="■   Encerrar gravação" if self.recorder else "●   Nova gravação",
                                  command=self.stop if self.recorder else self.new_record,
                                  state="disabled" if self.worker else "normal")
        self.import_btn.configure(state="disabled" if self.active else "normal")
        if not self.current:
            empty = ttk.Frame(self.body)
            empty.place(relx=.08, rely=.35)
            ttk.Label(empty, text="Sua primeira reunião", style="Title.TLabel").pack(anchor="w")
            ttk.Label(empty, text="Inicie uma gravação ou importe um arquivo para ver as falas e revisar os nomes.",
                      wraplength=430, style="Small.TLabel").pack(anchor="w", pady=(8, 0))
            return
        m = self.library.meeting(self.current)
        self.displayed_state = m["state"]
        header=ttk.Frame(self.body)
        header.pack(fill="x")
        if m["duration"]:
            ttk.Label(header,text=clock(m["duration"]),style="Clock.TLabel").pack(side="right",padx=(12,0))
        heading=ttk.Label(header,text=m["title"],style="Title.TLabel",wraplength=560)
        heading.pack(side="left",fill="x",expand=True)
        header.bind("<Configure>",lambda e:heading.configure(wraplength=max(200,e.width-125)))
        date = datetime.fromisoformat(m["created"]).strftime("%d/%m/%Y  ·  %H:%M")
        language=next((name for name,code in LANGS.items() if code==m["lang"]),m["lang"])
        ttk.Label(self.body,text=f"{date}    /    {language}    /    {STATES.get(m['state'],m['state'])}",
                  style="Mono.TLabel").pack(anchor="w",pady=(0,14))
        button(self.body, m["conversation_group"] or "Adicionar a grupo",
               lambda: self.edit_group(m)).pack(anchor="w", pady=(0, 10))
        if m["capture_warning"]:
            ttk.Label(self.body, text="Aviso da gravação · " + m["capture_warning"], wraplength=560).pack(anchor="w", pady=(0, 8))
        if m["state"] != "pronta":
            if m["state"]=="gravando" and self.recorder and self.current==self.active:
                self.live_meters=[]
                for name,color in (("Microfone",CYAN),("Chamada",AMBER)):
                    line=ttk.Frame(self.body,padding=(0,7))
                    line.pack(fill="x")
                    ttk.Label(line,text=name,foreground=color,width=12).pack(side="left")
                    value=ttk.Label(line,text="—",style="Mono.TLabel",width=12,anchor="e")
                    value.pack(side="right")
                    canvas=tk.Canvas(line,bg=PANEL,height=12,bd=0,highlightthickness=0)
                    canvas.pack(side="left",fill="x",expand=True)
                    self.live_meters.append((canvas,value,color))
            self.status_label = ttk.Label(self.body, text=m["detail"] or STATES.get(m["state"], ""), wraplength=520)
            self.status_label.pack(anchor="w", pady=(22, 12))
            if not self.active and m["state"] in ("erro", "salva", "interrompida"):
                button(self.body, "Processar áudio salvo", self.retry, True).pack(anchor="w")
            return
        rows = self.library.rows(self.current, limit=-1)
        if self.library.last_dismissed(self.current):
            button(self.body,"Restaurar último descarte",self.restore_review).pack(anchor="e",pady=(0,4))
        if not rows:
            ttk.Label(self.body, text="Nenhuma fala confirmada nesta gravação.").pack(anchor="w")
            return
        self.data = {r["seq"]: r for r in rows}
        self.map=TrackMap(self.body,self.library.folder(self.current),rows,m["duration"],self.mono,self.select_time)
        self.map.pack(fill="x",pady=(0,13))
        tabs = self.tabs = ttk.Notebook(self.body)
        tabs.pack(fill="both", expand=True)
        trans, voices, notes, summary = [ttk.Frame(tabs, padding=(3, 12, 3, 0)) for _ in range(4)]
        for pane, title in ((trans, "Transcrição"), (voices, "Vozes"), (notes, "Ata"), (summary, "Resumo")):
            tabs.add(pane, text=title)
        self.evidence = tk.StringVar(value="")
        self.speech_tree = evidence_table(trans, ("when", "who", "text"), ("Horário", "Voz", "Fala"), (75, 120, 335))
        self.speech_tree.bind("<<TreeviewSelect>>",lambda _:self.update_quote())
        self.speech_tree.bind("<Double-1>",lambda _:self.play_selected())
        info=ttk.Frame(trans,padding=(1,7,1,7))
        info.pack(fill="x")
        caption=ttk.Label(info,textvariable=self.evidence,wraplength=620)
        caption.pack(anchor="w")
        info.bind("<Configure>",lambda e:caption.configure(wraplength=max(200,e.width-10)))
        actions=ttk.Frame(trans)
        actions.pack(fill="x")
        button(actions,"Ouvir trecho",self.play_selected).pack(side="left",padx=(0,5))
        button(actions,"Corrigir voz",self.fix_segment).pack(side="left")
        pending=sum(bool(r["review_reason"]) for r in rows)
        self.filter_btn=None
        button(actions,"Conferir fala",self.review_speech,True).pack(side="right")
        if pending:
            self.filter_btn=button(actions,"",self.toggle_pending)
            self.filter_btn.pack(side="right",padx=5)
        else:
            self.only_pending=False
        self.fill_speech()
        grouped = {}
        for row in rows:
            key = row["key"]
            if key and "incerta" not in key:
                grouped.setdefault(key,[]).append(row)
        self.voice_rows = {}
        self.voice_samples = self.library.samples(self.current)
        for key, group in grouped.items():
            ranked = sorted(group,key=lambda r:(bool(r["overlap"]),bool(r["review_reason"]),-min(10,r["end"]-r["start"])))
            self.voice_rows[key] = ranked[0]
            if key not in self.voice_samples:
                self.voice_samples[key] = ranked[:2]
        hint = ("Ouça as amostras da voz antes de confirmar o nome." if grouped
                else "Nenhuma voz identificada nesta reunião.")
        if any(row["key"] not in grouped for row in rows):
            hint += " Atribua as falas sem voz identificada na aba Transcrição."
        ttk.Label(voices, text=hint, wraplength=510).pack(anchor="w", pady=(0, 10))
        self.voice_tree = evidence_table(voices, ("who", "count", "sample"), ("Voz", "Falas", "Amostra"), (130, 65, 315))
        for k, r in self.voice_rows.items():
            self.voice_tree.insert("", "end", iid=k, values=(r["speaker"], len(grouped[k]), r["text"]))
        if self.voice_rows:
            self.voice_tree.selection_set(next(iter(self.voice_rows)))
        controls = ttk.Frame(voices)
        controls.pack(fill="x", pady=(8, 0))
        first = button(controls, "Ouvir amostra 1", self.play_voice)
        first.pack(side="left", padx=(0, 7))
        second = button(controls, "Ouvir amostra 2", lambda:self.play_voice(1))
        second.pack(side="left",padx=(0,7))
        confirm = button(controls, "Confirmar nome", self.rename, True)
        confirm.pack(side="left")
        def update_samples(event=None):
            key = self.selected(self.voice_tree)
            first.configure(state="normal" if key else "disabled")
            second.configure(state="normal" if len(self.voice_samples.get(key,[]))>1 else "disabled")
            confirm.configure(state="normal" if key else "disabled")
        self.voice_tree.bind("<<TreeviewSelect>>", update_samples)
        update_samples()
        self.voice_tree.bind("<Double-1>", lambda _: self.rename())
        ttk.Label(notes, text="Trechos selecionados automaticamente. Abra um item para conferir a fala na transcrição.",
                  style="Small.TLabel", wraplength=580).pack(anchor="w", pady=(0, 10))
        if pending:
            ttk.Label(notes, text=f"{pending} trecho(s) aguardando revisão na aba Transcrição.").pack(anchor="w")
        self.note_tree = evidence_table(notes, ("kind", "when", "who", "text"), ("Tipo", "Horário", "Voz", "Trecho"), (131, 75, 110, 250))
        self.note_rows = {}
        for n in self.library.notes(self.current, limit=-1,include_pending=True):
            item = self.note_tree.insert("", "end", values=(n["kind"], clock(n["start"]), n["speaker"], n["text"]))
            self.note_rows[item] = n
        self.note_detail = tk.StringVar(value="")
        ttk.Label(notes, textvariable=self.note_detail, wraplength=570).pack(anchor="w", pady=(6, 0))
        self.note_tree.bind("<<TreeviewSelect>>", lambda _: self.show_note())
        self.note_tree.bind("<Double-1>", lambda _: self.open_note())
        button(notes, "Abrir fala de origem", self.open_note).pack(anchor="w", pady=(8, 0))
        if self.note_rows:
            self.note_tree.selection_set(next(iter(self.note_rows)))
        self.summary_pane(summary, self.current)

    def summary_pane(self, pane, mid):
        header = ttk.Frame(pane)
        header.pack(fill="x")
        status = ttk.Label(header, wraplength=500)
        status.pack(side="left", padx=(0, 8))
        tree = evidence_table(pane, ("when","who","quote"), ("Horário","Falante","Citação"), (75, 145, 375))
        def source():
            key = self.selected(tree)
            if key and int(key) in self.data:
                self.play(self.data[int(key)], exact=True)
        tree.bind("<Double-1>", lambda _: source())
        button(pane, "Ouvir citação", source).pack(anchor="w", pady=(8, 0))
        def start():
            if self.active or self.model_setup.status()["running"]:
                messagebox.showinfo("Resumo", "Aguarde o processamento ou instalação em andamento.", parent=self.root)
                return
            if not self.library.summary_enabled() or not self.model_setup.status()["summary"]["installed"]:
                self.show_models()
                return
            self.summary_job.start(mid)
            update()
        create = button(header,"Gerar resumo",start,True)
        create.pack(side="right", pady=(0, 6))
        cancel = button(header,"Cancelar",self.summary_job.stop)
        def update():
            if not pane.winfo_exists():
                return
            job = self.summary_job.status()
            if self.summary_job.running():
                create.configure(state="disabled")
                if job["id"] == mid:
                    status.configure(text=f"Analisando bloco {job.get('current', 0)} de {job.get('total', 0)}…")
                    cancel.pack(side="right", padx=6)
                pane.after(700, update)
                return
            cancel.pack_forget()
            create.configure(state="normal")
            result = self.library.summary(mid)
            tree.delete(*tree.get_children())
            for row in result["rows"]:
                tree.insert("", "end", iid=str(row["seq"]), values=(clock(row["start"]),row["speaker"],row["text"]))
            message = {"none":"Gere citações da transcrição com o Liquid.",
                       "stale":"A transcrição mudou. Gere o resumo novamente.",
                       "ready":"Citações da transcrição." if result["rows"] else "Nenhum trecho selecionado."}[result["state"]]
            if job and job["id"] == mid and job["state"] == "error":
                message = job["message"]
            status.configure(text=message)
        update()

    def fill_speech(self):
        selection=self.selected(self.speech_tree)
        self.speech_tree.delete(*self.speech_tree.get_children())
        total=0
        rows = self.data.values()
        if self.only_pending:
            def priority(row):
                reason = (row["review_reason"] or "").lower()
                material = any(word in reason for word in ("responsável","valor ou prazo","negação","eco"))
                return (not material, row["seq"])
            rows = sorted(rows,key=priority)
        for row in rows:
            flagged=bool(row["review_reason"])
            total+=flagged
            if self.only_pending and not flagged:
                continue
            when=clock(row["start"])+("  ◇" if flagged else "")
            self.speech_tree.insert("","end",iid=str(row["seq"]),values=(when,row["speaker"],row["text"]))
        items=self.speech_tree.get_children()
        if self.filter_btn:
            self.filter_btn.configure(text="Voltar à ordem da reunião" if self.only_pending else f"Pendências ({total})")
        if items:
            self.speech_tree.selection_set(selection if selection in items else items[0])
            self.update_quote()

    def toggle_pending(self):
        self.only_pending=not self.only_pending
        self.fill_speech()

    def focus_speech(self,seq):
        self.tabs.select(0)
        if not self.speech_tree.exists(str(seq)):
            self.only_pending=False
            self.fill_speech()
        self.speech_tree.selection_set(str(seq))
        self.speech_tree.see(str(seq))
        self.update_quote()

    def select_time(self,seconds,track):
        rows=[r for r in self.data.values() if r["track"]==track]
        if rows:
            nearest=min(rows,key=lambda r:max(r["start"]-seconds,seconds-r["end"],0))
            self.focus_speech(nearest["seq"])

    def selected(self, tree):
        selected = tree.selection()
        return selected[0] if selected else None

    def update_quote(self):
        seq = self.selected(self.speech_tree)
        if seq:
            row=self.data[int(seq)]
            self.evidence.set(f"{row['speaker']}   /   {clock(row['start'])}     {row['text']}")
            if self.map:
                self.map.mark(row["start"])

    def open_note(self):
        item = self.selected(self.note_tree)
        if item:
            seq = str(self.note_rows[item]["seq"])
            self.focus_speech(seq)

    def show_note(self):
        item = self.selected(self.note_tree)
        if item:
            note = self.note_rows[item]
            details = [note["text"]]
            if note["owner"]:
                details.append("Responsável provável · " + note["owner"])
            if note["deadline"]:
                details.append("Data mencionada · " + note["deadline"])
            if note["pending_reason"]:
                details.append(note["pending_reason"])
            self.note_detail.set("\n".join(details))

    def rename(self):
        key = self.selected(self.voice_tree)
        if key in self.voice_rows:
            name = ask_name(self.root,"Confirmar voz","Nome desta pessoa na reunião",self.voice_rows[key]["speaker"])
            if name:
                self.library.rename(self.current, key, name)
                self.render()
                self.tabs.select(1)
                self.voice_tree.selection_set(key)

    def fix_segment(self):
        seq = self.selected(self.speech_tree)
        if seq:
            row = self.data[int(seq)]
            initial = row["speaker"] if row["key"] in self.voice_rows else ""
            name = ask_name(self.root,"Corrigir trecho","Quem falou neste trecho?",initial)
            if name:
                self.library.assign(self.current, int(seq), name)
                self.render()
                self.speech_tree.selection_set(seq)
                self.speech_tree.see(seq)

    def review_speech(self):
        selected = self.selected(self.speech_tree)
        row = self.data.get(int(selected)) if selected else None
        if not row:
            row = next((r for r in self.data.values() if r["review_reason"]), None)
        if not row:
            return
        self.speech_tree.selection_set(str(row["seq"]))
        self.speech_tree.see(str(row["seq"]))
        win = modal(self.root, "Conferir fala")
        frame = ttk.Frame(win, padding=16)
        frame.pack()
        ttk.Label(frame,text="Conferir fala",style="Title.TLabel").pack(anchor="w")
        description = f"{clock(row['start'])}   /   {row['track'].capitalize()}   /   {row['speaker']}"
        if row["overlap"]:
            description += "   /   Vozes simultâneas"
        ttk.Label(frame,text=description,style="Mono.TLabel").pack(anchor="w",pady=(2,8))
        if row["review_reason"]:
            ttk.Label(frame, text=row["review_reason"], wraplength=510).pack(anchor="w", pady=5)
        listen=ttk.Frame(frame)
        listen.pack(fill="x")
        button(listen,"Ouvir áudio original",lambda: self.play(row,full=True)).pack(side="left")
        if row["track"]=="microfone" and (self.library.folder(self.current)/"chamada.wav").is_file():
            button(listen,"Ouvir saída no mesmo horário",lambda: self.play(dict(row,track="chamada"),full=True)).pack(side="left",padx=6)
        evidence = [("Whisper", row["raw_text"] or "Sem leitura neste trecho"), ("Com contexto",row["contextual"]),
                    ("Parakeet",row["independent"]), ("Parakeet em janela maior",row.get("independent_wide")),
                    ("Whisper em janela maior",row.get("whisper_wide")), ("Revisão",row.get("adjudication"))]
        if row["alternative"] and row["alternative"] not in {value for _,value in evidence}:
            evidence.append(("Alternativa",row["alternative"]))
        readings=ScrolledText(frame,width=62,height=5,wrap="word",relief="flat",padx=7,pady=4)
        readings.insert("1.0","\n".join(label+" · "+value for label,value in evidence if value))
        readings.configure(state="disabled")
        readings.pack(fill="x",pady=(8,5))
        ttk.Label(frame, text="Texto que você ouviu").pack(anchor="w")
        value = tk.Text(frame,width=62,height=4,wrap="word",relief="flat",padx=9,pady=7,highlightthickness=1,highlightbackground=EDGE,highlightcolor=CYAN)
        value.insert("1.0", "" if row["text"]=="[Fala a conferir]" else row["text"])
        value.pack(pady=4)
        if row["alternative"]:
            def use_alternative():
                value.delete("1.0","end")
                value.insert("1.0",row["alternative"])
            button(frame,"Usar alternativa",use_alternative).pack(anchor="w",pady=(0,6))
        def finish():
            following = []
            if self.only_pending:
                visible = list(self.speech_tree.get_children())
                pos = visible.index(str(row["seq"]))
                following = visible[pos+1:] + visible[:pos]
            win.destroy()
            self.render()
            if self.only_pending and following:
                self.focus_speech(int(following[0]))
            elif row["seq"] in self.data:
                self.focus_speech(row["seq"])
        def confirm():
            if row["review_reason"]:
                self.library.confirm_speech(self.current,row["seq"],value.get("1.0","end"))
            else:
                self.library.edit_accepted(self.current,row["seq"],row["text"],value.get("1.0","end"))
            finish()
        footer=ttk.Frame(frame)
        footer.pack(fill="x",pady=(8,0))
        def dismiss():
            self.library.dismiss_review(self.current,row["seq"])
            finish()
        if row["review_reason"]:
            button(footer,"Descartar eco ou ruído",dismiss).pack(side="left")
        button(footer,"Confirmar fala",confirm,True).pack(side="right")

    def restore_review(self):
        self.library.restore_last(self.current)
        self.render()

    def play_selected(self):
        seq = self.selected(self.speech_tree)
        if seq:
            self.play(self.data[int(seq)])

    def play_voice(self, index=0):
        key = self.selected(self.voice_tree)
        choices = self.voice_samples.get(key,[])
        if index < len(choices):
            self.play(choices[index],exact=True)

    def play(self, row, full=False, exact=False):
        if self.recorder:
            messagebox.showinfo("Gravação em andamento", "Encerre a gravação antes de ouvir os trechos.")
            return
        if self.play_lock.locked():
            return
        path = self.library.folder(self.current) / (row["track"] + ".wav")
        data = io.BytesIO()
        with wave.open(str(path), "rb") as src, wave.open(data, "wb") as out:
            rate = src.getframerate()
            src.setpos(min(src.getnframes(), max(0, int(row["start"] * rate))))
            out.setparams(src.getparams())
            length = max(0.,row["end"]-row["start"]) if exact else max(.4, row["end"] - row["start"] + .12)
            out.writeframes(src.readframes(int((length if full else min(12,length)) * rate)))
        def listen():
            with self.play_lock:
                try:
                    winsound.PlaySound(data.getvalue(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
                except RuntimeError:
                    self.root.after(0, lambda: messagebox.showerror("Reprodução", "Confira o dispositivo de saída de áudio."))
        threading.Thread(target=listen, daemon=True).start()

    def new_import(self):
        path = filedialog.askopenfilename(title="Importar reunião", filetypes=[("Áudio ou vídeo", "*.wav *.m4a *.mp3 *.mp4 *.mkv *.webm *.ogg *.flac *.aac *.mov"), ("Todos os arquivos", "*.*")])
        if path:
            self.setup_dialog(path)

    def new_record(self):
        self.setup_dialog()

    def setup_dialog(self, source=None):
        if self.active:
            return
        if self.summary_job.running():
            messagebox.showinfo("Resumo", "Aguarde o resumo local ou cancele na aba Resumo.", parent=self.root)
            return
        if not self.model_setup.status()["coreReady"]:
            self.show_models()
            return
        if self.play_lock.locked():
            messagebox.showinfo("Reprodução", "Aguarde o fim da amostra de voz.")
            return
        if not source:
            from capture import devices
            mics, outputs = devices()
            if not mics or not outputs:
                raise ValueError("Conecte um microfone e um fone ou alto-falante ao Windows.")
        window = modal(self.root, "Importar reunião" if source else "Nova gravação")
        panel = ttk.Frame(window, padding=20)
        panel.pack()
        ttk.Label(panel,text="Importar reunião" if source else "Nova gravação",style="Title.TLabel").pack(anchor="w",pady=(0,14))
        pending = self.library.next_call() if not source else {}
        plan = pending or (self.library.last_used_plan() if not source else {})
        using = tk.BooleanVar(window, value=bool(pending))
        personal=tk.BooleanVar(window,value=True)
        group=tk.BooleanVar(window,value=False)
        ttk.Label(panel, text="Nome da reunião").pack(anchor="w")
        title = ttk.Entry(panel, width=58)
        standard_title = Path(source).stem if source else datetime.now().strftime("Reunião de %d/%m às %Hh%M")
        title.insert(0, plan.get("title", standard_title))
        title.pack(fill="x", pady=(2, 12))
        def choose(label, values):
            ttk.Label(panel, text=label).pack(anchor="w")
            box = ttk.Combobox(panel, values=values, state="readonly", width=56)
            box.current(0)
            box.pack(fill="x", pady=(2, 12))
            return box
        language = choose("Idioma da conversa", list(LANGS))
        if plan:
            def sync_plan():
                if remote_option:
                    remote_option.configure(state="normal" if using.get() else "disabled")
                if using.get():
                    name = next(label for label, code in LANGS.items() if code==plan["lang"])
                    language.set(name)
                    language.configure(state="disabled")
                else:
                    language.configure(state="readonly")
                    language.current(0)
                if title.get() in (standard_title, plan["title"]):
                    title.delete(0, "end")
                    title.insert(0, plan["title"] if using.get() else standard_title)
            label = "Usar preparo do Codex nesta gravação" if pending else "Reutilizar o último briefing"
            ttk.Checkbutton(panel, text=label, variable=using,
                            command=sync_plan).pack(anchor="w")
            mode = ("1:1 · microfone pessoal e saída de " + plan["remote"]) if plan["remote"] else "Separação de vozes"
            terms_info=str(len(plan["terms"]))+" termos"
            if plan.get("learned_spellings"):
                terms_info+=f" · {len(plan['learned_spellings'])} grafias aprendidas"
            ttk.Label(panel, text=plan["title"]+" · "+mode+" · "+terms_info, wraplength=435,
                      style="Small.TLabel").pack(anchor="w",pady=(1,8))
            remote_option=None
            if plan["remote"]:
                remote_option=ttk.Checkbutton(panel,text="Há mais de uma pessoa na saída da chamada",variable=group)
                remote_option.pack(anchor="w",pady=(0,6))
            sync_plan()
        if not source:
            mic = choose("Microfone", [x["name"] for x in mics])
            output = choose("Saída usada pela chamada", [x["name"].replace(" [Loopback]", "") for x in outputs])
            ttk.Checkbutton(panel,text="Só eu falo neste microfone",variable=personal).pack(anchor="w",pady=(0,6))
            ttk.Label(panel, text="O áudio reproduzido nessa saída também entra na gravação. Avise os participantes.", wraplength=425, style="Small.TLabel").pack(anchor="w", pady=(0, 10))
        def begin():
            if self.active:
                return
            mid = self.library.create(title.get(), LANGS[language.get()], "importando" if source else "gravando")
            try:
                if source:
                    self.start_worker(mid, source)
                else:
                    from capture import Recorder
                    recorder = Recorder(self.library.folder(mid), mics[mic.current()], outputs[output.current()])
                    try:
                        pid=plan["id"] if plan and using.get() else None
                        self.library.use_plan(mid,pid,previous=not pending,personal_mic=personal.get(),group=group.get())
                    except Exception:
                        recorder.stop()
                        raise
                    self.recorder = recorder
                    self.active = mid
            except Exception as exc:
                self.library.status(mid, "erro", str(exc))
                raise
            finally:
                window.destroy()
                self.reload(mid)
        button(panel, "Importar e processar" if source else "Iniciar gravação", begin, True).pack(anchor="e")
        title.focus_set()
        title.selection_range(0, "end")

    def start_worker(self, mid, source=None):
        args = [str(PYTHON), "-s", "-X", "utf8", str(ROOT / "app" / "worker.py"), mid]
        if source:
            args.append(str(source))
        self.library.status(mid, "processando", "Preparando processamento…")
        with (self.library.folder(mid) / "processamento.log").open("ab") as log:
            self.worker = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
        self.active = mid

    def stop(self, reason=""):
        mid = self.active
        if not self.recorder:
            return
        duration = time.perf_counter() - self.recorder.started
        try:
            issues = self.recorder.stop()
        finally:
            self.recorder = self.active = None
        self.library.captured(mid, duration, " ".join(dict.fromkeys(x for x in (reason, issues) if x)))
        if reason or issues:
            messagebox.showwarning("Captura interrompida", (reason or issues) + "\nO trecho disponível foi salvo.")
        self.start_worker(mid)
        self.reload(mid)

    def retry(self):
        folder = self.library.folder(self.current)
        existing = any(p.is_file() and p.stat().st_size > 44 for p in folder.glob("*.wav"))
        source = None if existing else filedialog.askopenfilename(title="Selecionar gravação para recuperar esta reunião")
        if existing or source:
            self.start_worker(self.current, source)
            self.render()

    def poll(self):
        try:
            if self.recorder:
                issue = self.recorder.health()
                if issue:
                    self.stop(issue)
                elif self.status_label and self.current == self.active:
                    self.status_label.configure(text=f"●  Gravando   {clock(time.perf_counter()-self.recorder.started)}")
                    for (canvas,label,color),track in zip(self.live_meters or (),self.recorder.tracks):
                        db=track.meter_db-25*max(0,time.monotonic()-track.meter_time)
                        label.configure(text=f"{db:.0f} dBFS" if db>=-65 else "Sem sinal")
                        canvas.delete("all")
                        canvas.create_rectangle(0,0,canvas.winfo_width()*max(0,min(1,(db+65)/65)),12,fill=color,outline="")
            elif self.worker:
                mid = self.active
                if self.worker.poll() is not None:
                    self.worker = self.active = None
                    state = self.library.meeting(mid)["state"]
                    if state == "processando":
                        self.library.status(mid, "erro", "O processamento parou antes de terminar. Você pode tentar novamente.")
                    self.reload()
                elif self.current == mid and self.status_label:
                    self.status_label.configure(text=self.library.meeting(mid)["detail"])
            elif self.current and self.displayed_state == "processando":
                # Um processo pode ter sobrevivido ao fechamento inesperado da janela anterior.
                meeting = self.library.meeting(self.current)
                if meeting["state"] != "processando":
                    self.reload()
                else:
                    self.library.recover()
                    self.status_label.configure(text=meeting["detail"])
        finally:
            self.root.after(700, self.poll)

    def show_models(self):
        window = tk.Toplevel(self.root)
        window.title("Configurações")
        window.transient(self.root)
        panel = ttk.Frame(window, padding=18)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Modelos de voz", style="Title.TLabel").pack(anchor="w")
        enabled = tk.BooleanVar(window, value=self.library.summary_enabled())
        option = ttk.Checkbutton(panel, text="Ativar resumo local com o Liquid · CPU sob demanda",
                                 variable=enabled, command=lambda: update())
        option.pack(anchor="w", pady=(7, 1))
        summary = ttk.Label(panel, wraplength=460)
        summary.pack(anchor="w", pady=8)
        details = ttk.Label(panel, wraplength=460, justify="left")
        details.pack(anchor="w")
        status_line = ttk.Label(panel, wraplength=460)
        status_line.pack(anchor="w", pady=8)
        def install():
            try:
                if self.active or self.summary_job.running():
                    raise ValueError("Aguarde o processamento em andamento.")
                self.library.set_summary_enabled(enabled.get())
                self.model_setup.start(include_summary=enabled.get())
            except (OSError, ValueError) as exc:
                messagebox.showerror("Modelos de voz", str(exc), parent=window)
            else:
                update()
        commit = button(panel, "Instalar todos os modelos", install, True)
        commit.pack(anchor="e")
        def update():
            if not window.winfo_exists():
                return
            status = self.model_setup.status()
            extras = status["summary"]
            download = status["download"] + (extras["download"] if enabled.get() else 0)
            occupied = status["installedBytes"] + (extras["bytes"] if enabled.get() else 0)
            needed = extras["withVoiceRequired"] if enabled.get() else status["required"]
            summary.configure(text=(
                f"{download/1e9:.2f} GB para baixar · {occupied/1e9:.2f} GB instalados ao concluir\n"
                f"{needed/1e9:.2f} GB necessários durante a instalação · {status['free']/1e9:.2f} GB livres"
            ).replace(".", ","))
            option.configure(state="disabled" if status["running"] else "normal")
            lines = []
            for model in status["models"]:
                size = f"{model['bytes']/1e6:.1f}".replace(".", ",")
                lines.append(f"{model['name']} · {size} MB\n{model['config']}")
            details.configure(text="\n\n".join(lines))
            progress = status["progress"]
            ready = status["ready"] and (not enabled.get() or extras["installed"])
            message = "Os modelos selecionados estão disponíveis." if ready else status["detail"]
            if status["running"] and progress:
                message += f" · {progress['received']/progress['total']:.0%}"
            status_line.configure(text=message)
            commit.configure(text="Salvar configurações" if ready else "Instalar modelos selecionados",
                             state="disabled" if status["running"] or needed>status["free"] else "normal")
            if status["running"]:
                window.after(900, update)
        update()

    def connection(self):
        window = modal(self.root, "Conectar IA via MCP")
        panel = ttk.Frame(window, padding=18)
        panel.pack()
        ttk.Label(panel, text="Conectar IA", style="Title.TLabel").pack(anchor="w")
        ttk.Label(panel, text="Conecte este servidor ao cliente de IA por MCP via stdio para consultar falas e atas e preparar o idioma e o vocabulário da próxima gravação.", wraplength=480).pack(anchor="w", pady=(5, 12))
        config = {"mcpServers": {"outvoice": {"command": str(PYTHON),
                  "args": ["-s", "-X", "utf8", str(ROOT / "app" / "mcp_server.py")]}}}
        value = json.dumps(config, ensure_ascii=False, indent=2)
        box = tk.Text(panel, height=12, width=66, wrap="char", relief="flat", padx=8, pady=8)
        box.insert("1.0", value)
        box.configure(state="disabled")
        actions=ttk.Frame(panel)
        actions.pack(fill="x",pady=(8,0))
        def toggle():
            if box.winfo_manager():
                box.pack_forget()
                reveal.configure(text="Ver configuração")
            else:
                box.pack(fill="x",before=actions)
                reveal.configure(text="Ocultar configuração")
        reveal=button(actions,"Ver configuração",toggle)
        reveal.pack(side="left")
        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            copy_button.configure(text="Copiado")
        copy_button = button(actions, "Copiar configuração", copy, True)
        copy_button.pack(side="right")

    def close(self):
        if self.summary_job.running():
            if not messagebox.askyesno("Resumo", "Cancelar o resumo local e fechar o OutVoice?"):
                return
            self.summary_job.stop(wait=True)
        if self.recorder:
            if not messagebox.askyesno("Gravando", "Encerrar agora e salvar o áudio para processar depois?"):
                return
            duration = time.perf_counter() - self.recorder.started
            issue = self.recorder.stop()
            self.library.captured(self.active, duration, issue)
        if self.worker and self.worker.poll() is None:
            if not messagebox.askyesno("Processando", "Interromper o processamento? Você poderá retomá-lo na biblioteca."):
                return
            self.worker.terminate()
            self.worker.wait()
            if self.library.meeting(self.active)["state"] != "pronta":
                self.library.status(self.active, "interrompida")
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda kind, exc, tb: messagebox.showerror("OutVoice", str(exc), parent=root)
    library = Library()
    library.initialize()
    with (library.directory / "interface.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            messagebox.showinfo("OutVoice", "A biblioteca já está aberta em outra janela.")
            return
        library.recover()
        App(root, library)
        root.deiconify()
        root.mainloop()


if __name__ == "__main__":
    main()
