"""Local NDJSON bridge between the Windows desktop and a single OutVoice library."""
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import wave

from answer_assist import AnswerAssist
from live_audio import LiveAudio, whisper_decoder
from store import Library, ROOT
from paths import PYTHON
from model_setup import ModelSetup
from excerpts import SummaryJob


TRACKS = ("microfone", "chamada", "arquivo")
BUSY = "Já há uma gravação ou um processamento em andamento."


def track_data(folder, rows):
    from studio import envelope
    tracks = []
    for name in TRACKS:
        path = folder / (name + ".wav")
        if not path.is_file() and not any(r["track"] == name for r in rows):
            continue
        try:
            stat = path.stat()
            peaks = envelope(path, stat.st_size, stat.st_mtime_ns)
        except (OSError, EOFError, wave.Error):
            peaks = ()
        tracks.append({"name": name, "peaks": list(peaks)})
    return tracks


def voice_samples(library, mid, rows):
    samples = library.samples(mid)
    groups = {}
    for row in rows:
        groups.setdefault(row["key"], []).append(row)
    for key, group in groups.items():
        if key not in samples:
            group.sort(key=lambda r: (bool(r["overlap"]), bool(r["review_reason"]), -min(10., r["end"]-r["start"])))
            samples[key] = [{k:r[k] for k in ("key","track","start","end")} for r in group[:2]]
    return samples


class DesktopService:
    def __init__(self, library):
        self.library = library
        self.recorder = self.worker = self.active = None
        self.started = 0.
        self.closing = False
        self.guard = threading.RLock()
        self.finished = threading.Event()
        self.model_setup = ModelSetup()
        self.summary_job = SummaryJob(self.library, self.model_setup.root)
        self.assist = AnswerAssist(self.library, PYTHON)
        self.live_audio = None
        self.active_binding = None
        self.binding_pending = False
        self.binding_error = False
        self.library.recover()
        # A worker can finish normally even when the previous host window disappeared.
        self.active = next((m["id"] for m in self.library.meetings(limit=-1) if m["state"]=="processando"),None)
        if self.active:
            self.started = time.monotonic()

    @property
    def stage(self):
        return ("gravando" if self.recorder else "processando") if self.active else None

    def tick(self):
        if self.recorder:
            issue = self.recorder.health()
            if issue:
                self.stop_capture(issue)
            elif self.binding_pending:
                self._prepare_bound_assist()
        elif self.worker:
            if self.worker.poll() is not None:
                if self.library.meeting(self.active)["state"] == "processando":
                    self.library.status(self.active, "erro", "O processamento parou antes de terminar. Você pode tentar novamente.")
                self.active = self.worker = None
        elif self.active:
            # Recovery checks the real per-meeting process lock, including a worker from an old host.
            self.library.recover()
            if self.library.meeting(self.active)["state"] != "processando":
                self.active = None

    def monitor(self):
        while not self.finished.wait(.65):
            with self.guard:
                if not self.closing:
                    try:
                        self.tick()
                    except Exception as exc:
                        print("OutVoice · acompanhamento:",exc, file=sys.stderr, flush=True)

    def list(self):
        return {"meetings":self.library.meetings(limit=-1), "active":self.active, "stage":self.stage}

    def meeting(self, id):
        meeting = self.library.meeting(id)
        rows = self.library.rows(id, limit=-1)
        return {"meeting":meeting, "rows":rows, "notes":self.library.notes(id,limit=-1,include_pending=True),
                "samples":voice_samples(self.library,id,rows), "tracks":track_data(self.library.folder(id),rows),
                "canRestore":bool(self.library.last_dismissed(id)), "context":self.library.call_context(id),
                "summary":self.library.summary(id, rows), "assistBinding":self.active_binding if self.active == id else None}

    def status(self):
        levels = {"microfone":-100., "chamada":-100.}
        elapsed, detail = 0., ""
        if self.active:
            elapsed = max(0.,time.monotonic()-self.started)
            detail = self.library.meeting(self.active)["detail"] or ""
        if self.recorder:
            elapsed = max(0.,time.perf_counter()-self.recorder.started)
            for name,track in zip(levels,self.recorder.tracks):
                db = track.meter_db - 25*max(0.,time.monotonic()-track.meter_time)
                levels[name] = round(min(0.,max(-100.,float(db))),1)
        bound = None
        if self.recorder and self.active_binding:
            info = self.assistStatus(self.active)
            preparation = info.get("assistPreparation") or {}
            phase = preparation.get("state", "warming" if self.binding_pending else "idle")
            if self.binding_error or info.get("liveError"):
                phase = "error"
            elif phase == "ready" and not info.get("liveReady"):
                phase = "warming"
            bound = {"state":phase, "provider":preparation.get("provider", self.active_binding["provider"])}
        return {"active":self.active, "stage":self.stage, "detail":detail, "elapsed":round(elapsed,2),
                "levels":levels, "summaryJob":self.summary_job.status(), "boundAssist":bound}

    def setup(self, importing=False):
        if importing:
            return {"plan":None,"previous":None,"mics":[],"outputs":[]}
        from capture import devices
        mics, outputs = devices()
        def available(group):
            return [{"name":d["name"].removesuffix(" [Loopback]"),"index":int(d["index"])} for d in group]
        def scope(binding):
            return {key:binding[key] for key in ("id", "client", "project", "provider")} if binding else None
        def with_binding(plan):
            if plan:
                plan["assistBinding"] = scope(self.library.assist_binding_for(plan.get("client", ""), plan.get("project", "")))
            return plan or None
        return {"plan":with_binding(self.library.next_call()), "previous":with_binding(self.library.last_used_plan()),
                "mics":available(mics),"outputs":available(outputs),
                "assistBindings":[scope(binding) for binding in self.library.assist_bindings()]}

    def start_worker(self, mid, source=None):
        args = [str(PYTHON), "-s", "-X", "utf8", str(ROOT/"app/worker.py"), mid]
        if source:
            args.append(str(source))
        self.library.status(mid, "processando", "Preparando processamento…")
        try:
            with (self.library.folder(mid)/"processamento.log").open("ab") as log:
                self.worker = subprocess.Popen(args, stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                                               creationflags=subprocess.CREATE_NO_WINDOW,
                                               env=dict(os.environ,VOZES_DADOS=str(self.library.directory.resolve())))
        except OSError as exc:
            self.library.status(mid,"erro",str(exc))
            raise
        self.active, self.started = mid, time.monotonic()

    def start(self, title, lang, source=None, mic=None, output=None, planId=None, previous=False,
              personal=True, group=False, assistBindingId=None):
        if self.summary_job.running():
            raise ValueError("Aguarde o resumo local ou cancele na aba Resumo.")
        if self.active:
            raise ValueError(BUSY)
        if lang not in ("en","pt","es","auto"):
            raise ValueError("Confira o idioma da conversa.")
        if source is not None:
            if not isinstance(source,str) or not source.strip():
                raise ValueError("Selecione um arquivo de áudio ou vídeo.")
            path = Path(source).resolve()
            if not path.is_file():
                raise ValueError("O arquivo selecionado não está disponível.")
            mid = self.library.create(title or path.stem,lang,"importando")
            self.start_worker(mid,path)
        else:
            from capture import Recorder, devices
            binding = None
            if assistBindingId not in (None, ""):
                if not isinstance(assistBindingId, str) or not (binding := self.library.assist_binding(assistBindingId)):
                    raise ValueError("O vínculo de assistência mudou. Abra Nova gravação novamente.")
            mics, outputs = devices()
            chosen_mic = next((d for d in mics if d["index"] == mic),None)
            chosen_out = next((d for d in outputs if d["index"] == output),None)
            if chosen_mic is None or chosen_out is None:
                raise ValueError("Os dispositivos selecionados não estão disponíveis. Abra a configuração novamente.")
            if previous and not planId:
                planId = self.library.last_used_plan().get("id")
                if not planId:
                    raise ValueError("Não há briefing anterior para reutilizar.")
            mid = self.library.create(title or "Reunião",lang,"gravando")
            try:
                recorder = Recorder(self.library.folder(mid),chosen_mic,chosen_out)
                try:
                    self.library.use_plan(mid,planId,previous=previous,personal_mic=bool(personal),group=bool(group))
                    if planId and assistBindingId is None:
                        context = self.library.call_context(mid)
                        binding = self.library.assist_binding_for(context.get("client", ""), context.get("project", ""))
                except Exception:
                    recorder.stop()
                    raise
            except Exception as exc:
                self.library.status(mid,"erro",str(exc))
                raise
            self.active, self.recorder, self.started = mid, recorder, time.monotonic()
            self.active_binding = binding
            if binding:
                try:
                    self._start_live_assist(mid)
                except (OSError, RuntimeError):
                    self.binding_error = True
                self.binding_pending = True
                self._prepare_bound_assist()
        return {"id":mid}

    def _prepare_bound_assist(self):
        if self.assist.status().get("state") == "running":
            return
        binding = self.active_binding
        try:
            self.assist.prepare(self.active, binding["session"], binding["provider"], binding["prime"])
        except (OSError, RuntimeError):
            self.binding_error = True
        finally:
            self.binding_pending = False

    def stop_capture(self, reason="", process=True):
        if not self.recorder:
            raise ValueError("Não há gravação em andamento.")
        mid = self.active
        self._close_live_audio()
        self.assist.discard_preparation(mid)
        self.active_binding = None
        self.binding_pending = False
        self.binding_error = False
        duration = time.perf_counter()-self.recorder.started
        try:
            warning = self.recorder.stop() or ""
        except Exception as exc:
            warning = str(exc)
        self.recorder = self.active = None
        warning = " ".join(dict.fromkeys(s for s in (reason,warning) if s))
        self.library.captured(mid,duration,warning)
        if process:
            self.start_worker(mid)
        return {"id":mid,"warning":warning}

    def stop(self, id=None):
        if id is not None and id != self.active:
            raise ValueError("A gravação selecionada não está ativa.")
        return self.stop_capture()

    def retry(self, id, source=None):
        if self.summary_job.running():
            raise ValueError("Aguarde o resumo local ou cancele na aba Resumo.")
        if self.active:
            raise ValueError(BUSY)
        m = self.library.meeting(id)
        if m["state"] not in ("erro","interrompida","salva"):
            raise ValueError("Esta reunião não aguarda reprocessamento.")
        folder = self.library.folder(id)
        existing = any((folder/(key+".wav")).is_file() and (folder/(key+".wav")).stat().st_size > 44 for key in TRACKS)
        if not existing and not (source and Path(source).is_file()):
            raise ValueError("Selecione o arquivo original para recuperar esta reunião.")
        self.start_worker(id,None if existing else Path(source).resolve())
        return {"id":id}

    def review(self, id, seq, text, expected=None):
        row = next((r for r in self.library.rows(id,limit=-1) if r["seq"]==seq),None)
        if not row or (expected is not None and row["text"] != expected):
            raise ValueError("O trecho mudou. Abra a fala novamente.")
        if row["review_reason"]:
            self.library.confirm_speech(id,seq,text)
        else:
            self.library.edit_accepted(id,seq,row["text"],text)
        return True

    def dismiss(self, id, seq):
        row = next((r for r in self.library.rows(id,limit=-1) if r["seq"]==seq),None)
        if not row or not row["review_reason"]:
            raise ValueError("Escolha um trecho que aguarda revisão.")
        self.library.dismiss_review(id,seq)
        return True

    def restore(self, id, seq=None):
        if seq is None:
            self.library.restore_last(id)
        else:
            with self.library.connect(True) as c:
                if not c.execute("DELETE FROM dismissed_review WHERE meeting=? AND seq=?",(id,seq)).rowcount:
                    raise ValueError("Esse trecho já está visível.")
        return True

    def assign(self, id, seq, name):
        self.library.assign(id,seq,name)
        return True

    def rename(self, id, key, name):
        self.library.rename(id,key,name)
        return True

    def setGroup(self, id, name):
        return self.library.set_group(id, name)

    def models(self):
        return {**self.model_setup.status(), "summaryEnabled":self.library.summary_enabled()}

    def installModels(self, includeSummary=None):
        if includeSummary is not None and type(includeSummary) is not bool:
            raise ValueError("Preferência de resumo inválida.")
        if self.active or self.summary_job.running():
            raise ValueError(BUSY)
        if includeSummary is not None:
            self.library.set_summary_enabled(includeSummary)
        self.model_setup.start(include_summary=self.library.summary_enabled())
        return self.models()

    def startSummary(self, id):
        if self.active or self.model_setup.status()["running"]:
            raise ValueError("Aguarde o processamento de áudio ou a instalação dos modelos.")
        if self.library.meeting(id)["state"] != "pronta":
            raise ValueError("Espere pela transcrição antes de gerar o resumo.")
        if not self.library.summary_enabled() or not self.model_setup.status()["summary"]["installed"]:
            raise ValueError("Ative e instale o resumo local em Configurações.")
        return self.summary_job.start(id)

    def cancelSummary(self, id):
        state = self.summary_job.status()
        if state and state["id"] == id:
            self.summary_job.stop()
        return self.summary_job.status()

    def mcp(self):
        server = {"command":str(PYTHON),"args":["-s","-X","utf8",str(ROOT/"app/mcp_server.py")]}
        if self.library.directory.resolve() != (ROOT/"dados").resolve():
            server["env"] = {"VOZES_DADOS":str(self.library.directory.resolve())}
        return {"config":{"mcpServers":{"outvoice":server}}}

    def _close_live_audio(self):
        if self.live_audio is not None:
            for track in self.recorder.tracks:
                track.live = None
            self.live_audio.close()
            self.live_audio = None

    def enableAssist(self, id):
        if self.active != id or not self.recorder:
            raise ValueError("Não há gravação em andamento.")
        self._start_live_assist(id)
        self.binding_error = False
        return self.assistStatus(id)

    def _start_live_assist(self, id):
        if self.live_audio is None or self.live_audio.error:
            self._close_live_audio()
            lang = self.library.meeting(id)["lang"]
            self.live_audio = LiveAudio(lambda: whisper_decoder(self.model_setup.root / "whisper-turbo", lang))
            for track in self.recorder.tracks:
                track.live = self.live_audio

    def assistBindings(self):
        return self.library.assist_bindings()

    def saveAssistBinding(self, client, project, provider, session, prime=False):
        return self.library.save_assist_binding(client, project, provider, session, prime)

    def removeAssistBinding(self, id):
        return self.library.remove_assist_binding(id)

    def assistStatus(self, id):
        result = self.assist.status()
        if result.get("id") != id:
            result = {}
        source = self.live_audio if self.active == id else None
        result["live"] = bool(source and not source.error)
        if source:
            result.update(liveReady=source.ready, liveError=source.error)
        preparation = self.assist.preparation(id)
        result["assistPreparation"] = preparation
        result["codexPreparation"] = preparation if preparation and preparation["provider"] == "codex" else None
        return result

    def prepareAssist(self, id, session, provider="codex", prime=False):
        meeting = self.library.meeting(id)
        if meeting["state"] == "pronta" or self.active == id and self.recorder:
            self.assist.prepare(id, session, provider, prime)
            if self.active == id and self.recorder:
                self.binding_error = False
        return self.assistStatus(id)

    def startAssist(self, id, provider, session, question="", at=None):
        if self.active == id and self.recorder:
            if self.live_audio is None:
                raise ValueError("Ative a transcrição ao vivo nesta reunião.")
            at = time.perf_counter() - self.recorder.started
            return self.assist.start(id, provider, session, question, at, self.live_audio)
        meeting = self.library.meeting(id)
        if meeting["state"] != "pronta":
            raise ValueError("Espere pela transcrição antes de gerar uma sugestão.")
        if not isinstance(at, (int, float)) or not 0 < at <= meeting["duration"] + .01:
            raise ValueError("Selecione um horário válido da reunião.")
        return self.assist.start(id, provider, session, question, at)

    def cancelAssist(self, id):
        if self.assist.status().get("id") == id:
            self.assist.stop()
        return self.assistStatus(id)

    def shutdown(self, confirm=False):
        if not confirm and (self.recorder or self.worker or self.summary_job.running()):
            if self.summary_job.running():
                kind = "summary"
                message = "Cancelar o resumo local e fechar o OutVoice?"
            else:
                kind = "recording" if self.recorder else "processing"
                message = ("Encerrar e salvar o áudio para processar depois?" if self.recorder else
                           "Interromper o processamento? Você poderá retomá-lo na biblioteca.")
            return {"needsConfirmation":True,"kind":kind,"message":message}
        if self.recorder:
            self.stop_capture(process=False)
        if self.worker:
            if self.worker.poll() is None:
                self.worker.terminate()
                self.worker.wait()
            if self.library.meeting(self.active)["state"] == "processando":
                self.library.status(self.active,"interrompida","O áudio foi preservado para retomar o processamento.")
            self.active = self.worker = None
        self.closing = True
        self.assist.close()
        self.summary_job.stop(wait=True)
        return True if confirm else {"needsConfirmation":False}

    def dispatch(self, method, params):
        if method not in ("list","meeting","status","setup","start","stop","retry","review","dismiss","restore",
                          "assign","rename","setGroup","models","installModels","startSummary","cancelSummary",
                          "mcp","shutdown","enableAssist","assistStatus","prepareAssist","startAssist","cancelAssist",
                          "assistBindings","saveAssistBinding","removeAssistBinding"):
            raise ValueError("Operação desconhecida.")
        if not isinstance(params,dict):
            raise ValueError("Parâmetros inválidos.")
        with self.guard:
            self.tick()
            return getattr(self,method)(**params)

    def disconnected(self):
        self.finished.set()
        with self.guard:
            self.closing = True
            self.summary_job.stop(wait=True)
            if self.recorder:
                self.stop_capture("A janela se desconectou. O áudio disponível foi salvo.",process=False)
            self.assist.close()
            # A worker owns its own processing lock and may finish after an unexpected host exit.


def serve(lines, replies, library):
    library.directory.mkdir(parents=True,exist_ok=True)
    with (library.directory/"interface.lock").open("a+b") as lock:
        lock.seek(0)
        service = None
        startup_error = ""
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            startup_error = "A biblioteca já está aberta em outra janela."
        else:
            try:
                library.initialize()
                service = DesktopService(library)
            except Exception as exc:
                startup_error = str(exc)
        if service:
            threading.Thread(target=service.monitor,name="VozesMonitor",daemon=True).start()
        try:
            for line in lines:
                request_id = None
                try:
                    request = json.loads(line)
                    request_id = request["id"]
                    method = request["method"]
                    if service:
                        result = service.dispatch(method,request.get("params",{}))
                    elif method == "shutdown":
                        result = True if request.get("params",{}).get("confirm") else {"needsConfirmation":False}
                    else:
                        raise ValueError(startup_error)
                    reply = {"id":request_id,"result":result}
                except Exception as exc:
                    reply = {"id":request_id,"error":str(exc)}
                replies.write(json.dumps(reply,ensure_ascii=False,allow_nan=False)+"\n")
                replies.flush()
                if (service and service.closing) or (not service and request_id is not None and request.get("method")=="shutdown"):
                    break
        finally:
            if service:
                service.disconnected()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8-sig")
    # PortAudio and third-party modules can write diagnostic text directly to native stdout.
    # Keep a separate protocol descriptor; send those diagnostics to the host's stderr log.
    with os.fdopen(os.dup(sys.stdout.fileno()),"w",encoding="utf-8",newline="\n") as protocol:
        os.dup2(sys.stderr.fileno(),sys.stdout.fileno())
        serve(sys.stdin,protocol,Library())
