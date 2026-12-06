import os
import hashlib
import json
import re
import sqlite3
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSIST_BINDING_FIELDS = "id,client,project,provider,session,prime"


def folded(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


def clock(seconds):
    minutes, sec = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{sec:02}" if hours else f"{minutes:02}:{sec:02}"


def vocabulary(terms):
    """Plain ASR hints and exact spoken-to-written forms for this meeting."""
    hints, spellings = {}, {}
    for term in terms:
        if "→" not in term:
            hints.setdefault(term.casefold(), term)
            continue
        parts = [part.strip() for part in term.split("→")]
        if len(parts) != 2 or not all(any(c.isalnum() for c in part) for part in parts):
            raise ValueError("Use a forma pronunciada → grafia oficial.")
        spoken, written = parts
        for surface in (spoken, written):
            key = surface.casefold()
            if spellings.setdefault(key, written) != written:
                raise ValueError("Cada pronúncia deve ter uma única grafia no preparo.")
            hints.setdefault(key, surface)
    return list(hints.values()), spellings


def apply_spellings(text, spellings):
    if not spellings:
        return text
    choices = "|".join(re.escape(s) for s in sorted(spellings, key=len, reverse=True))
    return re.sub(r"(?<!\w)(?:" + choices + r")(?!\w)",
                  lambda m: spellings.get(m[0].casefold(), m[0]), text, flags=re.I)


def merge_terms(existing, additions):
    result = {x.casefold(): x for x in existing}
    for item in additions:
        term = " ".join(item.split())
        if not term or len(term) > 80 or not any(c.isalnum() for c in term):
            raise ValueError("Cada termo precisa ter de 1 a 80 caracteres e incluir letras ou números.")
        result.setdefault(term.casefold(), term)
    terms = list(result.values())
    if len(terms) > 40 or len(", ".join(terms)) > 650:
        raise ValueError("Use até 40 termos curtos, com no máximo 650 caracteres no total.")
    vocabulary(terms)
    return terms


def corrected_spellings(before, after, canonical_terms):
    """Extract a short changed spelling only when the edit names an approved technical term."""
    word = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
    original, edited = list(word.finditer(before)), list(word.finditer(after))
    left = [w[0].casefold() for w in original]
    right = [w[0].casefold() for w in edited]
    protected = {"no","not","never","nor","without","can","will","may","must","by","am","pm",
                 "não","nunca","sem","nem","sin","jamás","hours","days","weeks","horas","dias","semanas"}
    pairs = {}
    for op, a, b, i, j in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op != "replace" or not 1 <= b-a <= 3 or j-i != 1:
            continue
        target = canonical_terms.get(right[i])
        if not target or len(target) < 5 or not target.replace("-", "").isalpha():
            continue
        spoken = before[original[a].start():original[b-1].end()].strip().casefold()
        if not re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+){0,2}", spoken):
            continue
        if protected.intersection(re.split(r"[ -]",spoken)):
            continue
        surface = re.sub(r"[ -]", "", spoken)
        reference = target.casefold().replace("-", "")
        if surface[:1] != reference[:1] and surface[1:] != reference[1:]:
            continue
        if SequenceMatcher(None, surface, reference).ratio() >= .72:
            pairs[spoken] = target
    return pairs


class Library:
    def __init__(self, directory=None):
        self.directory = Path(directory or os.environ.get("VOZES_DADOS") or ROOT / "dados")
        self.db = self.directory / "biblioteca.sqlite3"

    @contextmanager
    def connect(self, write=False):
        uri = self.db.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
        conn = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.create_function("fold", 1, folded)
            with conn:
                yield conn
        finally:
            conn.close()

    def initialize(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with self.connect(True) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS meeting (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL,
                    state TEXT NOT NULL, lang TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                    duration REAL NOT NULL DEFAULT 0, capture_warning TEXT NOT NULL DEFAULT '',
                    conversation_group TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS speaker (
                    meeting TEXT NOT NULL REFERENCES meeting(id), key TEXT NOT NULL,
                    name TEXT NOT NULL, PRIMARY KEY(meeting, key));
                CREATE TABLE IF NOT EXISTS speech (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, key TEXT NOT NULL,
                    start REAL NOT NULL, end REAL NOT NULL, track TEXT NOT NULL, text TEXT NOT NULL,
                    PRIMARY KEY(meeting,seq),
                    FOREIGN KEY(meeting,key) REFERENCES speaker(meeting,key));
                CREATE TABLE IF NOT EXISTS library_setting (
                    name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meeting_summary (
                    meeting TEXT PRIMARY KEY REFERENCES meeting(id) ON DELETE CASCADE,
                    source_hash TEXT NOT NULL, selection TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS note (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL,
                    owner_is_speaker INTEGER NOT NULL, deadline TEXT NOT NULL,
                    PRIMARY KEY(meeting,seq,kind),
                    FOREIGN KEY(meeting,seq) REFERENCES speech(meeting,seq));
                CREATE TABLE IF NOT EXISTS next_call (
                    slot INTEGER PRIMARY KEY CHECK(slot=1), id TEXT NOT NULL, title TEXT NOT NULL,
                    lang TEXT NOT NULL, remote TEXT NOT NULL, terms TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS call_context (
                    meeting TEXT PRIMARY KEY REFERENCES meeting(id), remote TEXT NOT NULL,
                    terms TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS capture_mode (
                    meeting TEXT PRIMARY KEY REFERENCES meeting(id), personal_mic INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS speech_review (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, reason TEXT NOT NULL,
                    alternative TEXT NOT NULL, PRIMARY KEY(meeting,seq),
                    FOREIGN KEY(meeting,seq) REFERENCES speech(meeting,seq) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS dismissed_review (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, PRIMARY KEY(meeting,seq),
                    FOREIGN KEY(meeting,seq) REFERENCES speech_review(meeting,seq) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS speech_evidence (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, raw_text TEXT NOT NULL,
                    contextual TEXT NOT NULL, independent TEXT NOT NULL, risk TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0, overlap INTEGER NOT NULL DEFAULT 0,
                    selected_alt TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(meeting,seq),
                    FOREIGN KEY(meeting,seq) REFERENCES speech(meeting,seq) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS confirmed_speaker (
                    meeting TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY(meeting,key),
                    FOREIGN KEY(meeting,key) REFERENCES speaker(meeting,key) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS voice_sample (
                    meeting TEXT NOT NULL, key TEXT NOT NULL, rank INTEGER NOT NULL,
                    track TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL,
                    PRIMARY KEY(meeting,key,rank),
                    FOREIGN KEY(meeting,key) REFERENCES speaker(meeting,key) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS pending_note (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL,
                    PRIMARY KEY(meeting,seq),
                    FOREIGN KEY(meeting,seq) REFERENCES speech_review(meeting,seq) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS vocabulary_scope (
                    id TEXT PRIMARY KEY, client TEXT NOT NULL, project TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS assist_binding (
                    id TEXT PRIMARY KEY, client TEXT NOT NULL, project TEXT NOT NULL,
                    client_key TEXT NOT NULL, project_key TEXT NOT NULL,
                    provider TEXT NOT NULL CHECK(provider IN ('codex','claude')),
                    session TEXT NOT NULL, prime INTEGER NOT NULL CHECK(prime IN (0,1)),
                    UNIQUE(client_key,project_key));
                CREATE TABLE IF NOT EXISTS vocabulary_entry (
                    client TEXT NOT NULL, project TEXT NOT NULL, term_key TEXT NOT NULL,
                    term TEXT NOT NULL, category TEXT NOT NULL, source TEXT NOT NULL,
                    PRIMARY KEY(client,project,term_key));
                CREATE TABLE IF NOT EXISTS briefing_term (
                    id TEXT NOT NULL, term_key TEXT NOT NULL, term TEXT NOT NULL,
                    category TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY(id,term_key));
                CREATE TABLE IF NOT EXISTS review_spelling (
                    meeting TEXT NOT NULL REFERENCES meeting(id), seq INTEGER NOT NULL,
                    spoken TEXT NOT NULL, written TEXT NOT NULL, origin TEXT NOT NULL,
                    PRIMARY KEY(meeting,seq,spoken));
                CREATE TABLE IF NOT EXISTS call_spelling (
                    meeting TEXT NOT NULL REFERENCES meeting(id), spoken TEXT NOT NULL, written TEXT NOT NULL,
                    PRIMARY KEY(meeting,spoken));
                CREATE TABLE IF NOT EXISTS spelling_snapshot (
                    meeting TEXT PRIMARY KEY REFERENCES meeting(id));
                CREATE TABLE IF NOT EXISTS context_reading (
                    meeting TEXT NOT NULL, seq INTEGER NOT NULL, independent_wide TEXT NOT NULL,
                    whisper_wide TEXT NOT NULL, adjudication TEXT NOT NULL,
                    PRIMARY KEY(meeting,seq),
                    FOREIGN KEY(meeting,seq) REFERENCES speech(meeting,seq) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS data_migration (name TEXT PRIMARY KEY);
            """)
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(meeting)")}
            if "capture_warning" not in columns:
                conn.execute("ALTER TABLE meeting ADD COLUMN capture_warning TEXT NOT NULL DEFAULT ''")
            if "conversation_group" not in columns:
                conn.execute("ALTER TABLE meeting ADD COLUMN conversation_group TEXT NOT NULL DEFAULT ''")
            if conn.execute("INSERT OR IGNORE INTO data_migration VALUES('meeting-evidence-v1')").rowcount:
                from notes import pending_kind
                legacy = conn.execute("""SELECT v.meeting,v.seq,u.text,v.alternative FROM speech_review v
                        JOIN speech u USING(meeting,seq)""").fetchall()
                for mid,seq,quote,alt in legacy:
                    kind = pending_kind(quote,alt)
                    if kind:
                        conn.execute("INSERT OR IGNORE INTO pending_note VALUES(?,?,?)", (mid,seq,kind))

    def folder(self, mid):
        return self.directory / "audio" / uuid.UUID(hex=mid).hex

    @staticmethod
    def _plan(row):
        if not row:
            return {}
        plan = dict(row)
        plan["terms"] = json.loads(plan["terms"])
        return plan

    def _scoped_plan(self, c, row):
        plan = self._plan(row)
        if plan:
            scope = c.execute("SELECT client,project FROM vocabulary_scope WHERE id=?", (plan["id"],)).fetchone()
            if scope:
                plan.update(dict(scope))
                if "lang" in plan:
                    learned = self._project_spellings(c,*scope,plan["lang"])
                    if learned:
                        plan["learned_spellings"] = learned
            detail = [dict(r) for r in c.execute("SELECT term,category,source FROM briefing_term WHERE id=? ORDER BY rowid", (plan["id"],))]
            if detail:
                plan["vocabulary"] = detail
        return plan

    def next_call(self):
        with self.connect() as c:
            return self._scoped_plan(c, c.execute("SELECT id,title,lang,remote,terms FROM next_call WHERE slot=1").fetchone())

    def last_used_plan(self):
        with self.connect() as c:
            row = c.execute("""SELECT m.id,m.title,m.lang,p.remote,p.terms FROM call_context p
                JOIN meeting m ON p.meeting=m.id ORDER BY m.created DESC,m.rowid DESC LIMIT 1""").fetchone()
            return self._scoped_plan(c, row)

    def prepare_call(self, title, lang, remote, terms, client="", project=""):
        title, remote = title.strip(), remote.strip()
        client, project = client.strip(), project.strip()
        scope_key = (folded(client), folded(project))
        if max(len(client),len(project)) > 100 or (project and not client):
            raise ValueError("Informe o cliente do projeto e limite cada nome a 100 caracteres.")
        if not 1 <= len(title) <= 140 or len(remote) > 80 or lang not in ("en", "pt", "es", "auto"):
            raise ValueError("Confira título, idioma e nome do participante.")
        with self.connect(True) as c:
            c.execute("BEGIN IMMEDIATE")
            prev = self._scoped_plan(c, c.execute("SELECT id,title,lang,remote,terms FROM next_call WHERE slot=1").fetchone())
            same = (prev and (prev["title"],prev["lang"],prev["remote"]) == (title,lang,remote)
                    and (folded(prev.get("client","")),folded(prev.get("project",""))) == scope_key)
            entries = c.execute("""SELECT term_key,term,category,source FROM vocabulary_entry
                WHERE client=? AND project IN ('',?) ORDER BY length(project),rowid""", scope_key).fetchall() if client else []
            terms = merge_terms(prev["terms"] if same else [e["term"] for e in entries], terms)
            pid = prev["id"] if same else uuid.uuid4().hex
            if prev and not same:
                c.execute("DELETE FROM vocabulary_scope WHERE id=?", (prev["id"],))
                c.execute("DELETE FROM briefing_term WHERE id=?", (prev["id"],))
            if client:
                c.execute("INSERT OR REPLACE INTO vocabulary_scope VALUES(?,?,?)", (pid,client,project))
                if not same:
                    c.executemany("INSERT OR REPLACE INTO briefing_term VALUES(?,?,?,?,?)", [(pid,*entry) for entry in entries])
            c.execute("INSERT OR REPLACE INTO next_call VALUES (1,?,?,?,?,?)",
                      (pid, title, lang, remote, json.dumps(terms)))
            return self._scoped_plan(c,c.execute("SELECT id,title,lang,remote,terms FROM next_call WHERE id=?", (pid,)).fetchone())

    def add_terms(self, pid, terms, category="", source="", remember=False):
        category, source = category.strip(), source.strip()
        if len(category)>64 or len(source)>500:
            raise ValueError("Use uma categoria de até 64 caracteres e uma origem de até 500.")
        with self.connect(True) as c:
            c.execute("BEGIN IMMEDIATE")
            plan = self._scoped_plan(c,c.execute("SELECT id,title,lang,remote,terms FROM next_call WHERE id=?", (pid,)).fetchone())
            if not plan:
                raise ValueError("Este preparo já foi usado ou substituído. Consulte a próxima reunião.")
            plan["terms"] = merge_terms(plan["terms"], terms)
            additions = [(t.casefold(),t,category,source) for t in merge_terms([], terms)]
            if remember:
                if not plan.get("client"):
                    raise ValueError("Informe um cliente no preparo para reutilizar o vocabulário.")
                c.executemany("INSERT OR REPLACE INTO vocabulary_entry VALUES(?,?,?,?,?,?)",
                    [(folded(plan["client"]),folded(plan["project"]),*e) for e in additions])
            if remember or category or source:
                c.executemany("INSERT OR REPLACE INTO briefing_term VALUES(?,?,?,?,?)", [(pid,*e) for e in additions])
            c.execute("UPDATE next_call SET terms=? WHERE id=?", (json.dumps(plan["terms"]), pid))
            return self._scoped_plan(c,c.execute("SELECT id,title,lang,remote,terms FROM next_call WHERE id=?", (pid,)).fetchone())

    def use_plan(self, mid, pid=None, previous=False, personal_mic=None, group=False):
        # Consume only after both audio devices opened successfully. A failed start retains the plan.
        with self.connect(True) as c:
            c.execute("BEGIN IMMEDIATE")
            if personal_mic is not None:
                c.execute("INSERT INTO capture_mode VALUES(?,?)",(mid,int(personal_mic)))
            if not pid:
                return
            if previous:
                plan = c.execute("""SELECT m.lang,p.remote,p.terms FROM call_context p
                    JOIN meeting m ON p.meeting=m.id WHERE m.id=?""", (pid,)).fetchone()
            else:
                plan = c.execute("SELECT * FROM next_call WHERE id=?", (pid,)).fetchone()
            if not plan:
                raise ValueError("O preparo mudou. Abra Nova gravação novamente.")
            c.execute("INSERT INTO call_context VALUES(?,?,?)", (mid, "" if group else plan["remote"], plan["terms"]))
            c.execute("INSERT INTO vocabulary_scope SELECT ?,client,project FROM vocabulary_scope WHERE id=?", (mid,pid))
            c.execute("INSERT INTO briefing_term SELECT ?,term_key,term,category,source FROM briefing_term WHERE id=?", (mid,pid))
            c.execute("UPDATE meeting SET lang=? WHERE id=?", (plan["lang"], mid))
            self._freeze_spellings(c,mid)
            if not previous:
                c.execute("DELETE FROM next_call WHERE id=?", (pid,))
                c.execute("DELETE FROM vocabulary_scope WHERE id=?", (pid,))
                c.execute("DELETE FROM briefing_term WHERE id=?", (pid,))

    def call_context(self, mid):
        with self.connect() as c:
            context=self._scoped_plan(c,c.execute("SELECT meeting AS id,remote,terms FROM call_context WHERE meeting=?", (mid,)).fetchone())
            context.pop("id", None)
            mode=c.execute("SELECT personal_mic FROM capture_mode WHERE meeting=?",(mid,)).fetchone()
            if mode is not None:
                context["personal_mic"]=bool(mode[0])
            learned=dict(c.execute("SELECT spoken,written FROM call_spelling WHERE meeting=? ORDER BY spoken",(mid,)))
            if learned:
                context["learned_spellings"]=learned
            return context

    @staticmethod
    def _assist_binding(row):
        return {**dict(row), "prime": bool(row["prime"])} if row else None

    def assist_bindings(self):
        with self.connect() as c:
            return [self._assist_binding(row) for row in c.execute(f"""SELECT {ASSIST_BINDING_FIELDS}
                        FROM assist_binding ORDER BY client_key,project_key""")]

    def assist_binding(self, id):
        with self.connect() as c:
            return self._assist_binding(c.execute(f"SELECT {ASSIST_BINDING_FIELDS} FROM assist_binding WHERE id=?", (id,)).fetchone())

    def assist_binding_for(self, client, project=""):
        if not client:
            return None
        with self.connect() as c:
            row = c.execute(f"""SELECT {ASSIST_BINDING_FIELDS} FROM assist_binding
                WHERE client_key=? AND project_key IN ('',?) ORDER BY project_key DESC LIMIT 1""",
                (folded(client.strip()), folded(project.strip()))).fetchone()
            return self._assist_binding(row)

    def save_assist_binding(self, client, project, provider, session, prime=False):
        if not isinstance(client, str) or not isinstance(project, str):
            raise ValueError("Informe o cliente do vínculo e limite cada nome a 100 caracteres.")
        client, project = client.strip(), project.strip()
        if not folded(client) or max(len(client), len(project)) > 100:
            raise ValueError("Informe o cliente do vínculo e limite cada nome a 100 caracteres.")
        if provider not in ("codex", "claude"):
            raise ValueError("Escolha Codex ou Claude Code.")
        try:
            session = str(uuid.UUID(session.strip()))
        except (AttributeError, ValueError):
            raise ValueError("Informe um ID de sessão válido.") from None
        keys = folded(client), folded(project)
        with self.connect(True) as c:
            row = c.execute(f"""INSERT INTO assist_binding VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(client_key,project_key) DO UPDATE SET client=excluded.client,project=excluded.project,
                    provider=excluded.provider,session=excluded.session,prime=excluded.prime
                RETURNING {ASSIST_BINDING_FIELDS}""", (uuid.uuid4().hex, client, project, *keys, provider, session,
                    int(provider == "claude" and prime is True))).fetchone()
            return self._assist_binding(row)

    def remove_assist_binding(self, id):
        with self.connect(True) as c:
            return bool(c.execute("DELETE FROM assist_binding WHERE id=?", (id,)).rowcount)

    @staticmethod
    def _project_spellings(c, client, project, lang):
        # Conflicting spellings stay inactive until the source corrections agree.
        if lang == "auto":
            return {}
        return dict(c.execute("""SELECT r.spoken,min(r.written) FROM review_spelling r
            JOIN vocabulary_scope v ON r.meeting=v.id JOIN meeting m ON m.id=r.meeting
            WHERE fold(v.client)=? AND fold(v.project)=? AND m.lang=?
            GROUP BY r.spoken HAVING count(DISTINCT r.written)=1 ORDER BY r.spoken""",
            (folded(client),folded(project),lang)))

    def _freeze_spellings(self,c,mid):
        scope=c.execute("""SELECT v.client,v.project,m.lang FROM vocabulary_scope v JOIN meeting m USING(id)
                           WHERE id=?""",(mid,)).fetchone()
        if not scope or not c.execute("INSERT OR IGNORE INTO spelling_snapshot VALUES(?)",(mid,)).rowcount:
            return
        if not c.execute("SELECT 1 FROM call_spelling WHERE meeting=?",(mid,)).fetchone():
            learned=self._project_spellings(c,*scope)
            c.executemany("INSERT INTO call_spelling VALUES(?,?,?)",[(mid,k,v) for k,v in learned.items()])

    def prepare_processing(self,mid):
        # A running older recorder may have started this meeting without taking
        # a vocabulary snapshot. The new worker can still take it before its first decode.
        with self.connect(True) as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("SELECT 1 FROM speech WHERE meeting=?",(mid,)).fetchone():
                self._freeze_spellings(c,mid)

    @staticmethod
    def _learn_edit(c, mid, seq, text):
        c.execute("DELETE FROM review_spelling WHERE meeting=? AND seq=?",(mid,seq))
        scoped=c.execute("""SELECT v.client FROM vocabulary_scope v JOIN meeting m USING(id)
                            WHERE id=? AND m.lang!='auto'""",(mid,)).fetchone()
        if not scoped or not scoped[0]:
            return
        original=c.execute("SELECT raw_text FROM speech_evidence WHERE meeting=? AND seq=?",(mid,seq)).fetchone()
        if not original or not original[0]:
            return
        terms=c.execute("""SELECT term FROM briefing_term WHERE id=? AND fold(category) IN
            ('tecnologia','biblioteca','framework','technology','library','produto','product','tech')""",(mid,))
        targets=[row[0].split("→")[-1].strip() for row in terms]
        targets.extend(r[0] for r in c.execute("SELECT written FROM call_spelling WHERE meeting=?",(mid,)))
        corrections=corrected_spellings(original[0],text,{term.casefold():term for term in targets})
        c.executemany("INSERT INTO review_spelling VALUES(?,?,?,?,'revisão humana')",
                      [(mid,seq,k,v) for k,v in corrections.items()])

    def create(self, title, lang, state):
        mid = uuid.uuid4().hex
        self.folder(mid).mkdir(parents=True)
        with self.connect(True) as conn:
            conn.execute("INSERT INTO meeting(id,title,created,state,lang) VALUES(?,?,?,?,?)",
                         (mid, title.strip()[:180] or "Reunião", datetime.now().astimezone().isoformat(timespec="seconds"), state, lang))
        return mid

    def status(self, mid, state, detail=""):
        with self.connect(True) as conn:
            conn.execute("UPDATE meeting SET state=?,detail=? WHERE id=?", (state, detail, mid))

    def captured(self, mid, duration, warning):
        with self.connect(True) as conn:
            conn.execute("UPDATE meeting SET state='salva',duration=?,capture_warning=? WHERE id=?", (duration, warning, mid))

    @contextmanager
    def processing_lock(self, mid):
        import msvcrt

        with (self.folder(mid) / "processo.lock").open("a+b") as f:
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                yield False
            else:
                yield True

    def recover(self):
        with self.connect(True) as conn:
            pending = conn.execute("SELECT id FROM meeting WHERE state IN ('gravando','processando','importando')").fetchall()
            for row in pending:
                with self.processing_lock(row["id"]) as free:
                    if free:
                        conn.execute("""UPDATE meeting SET state='interrompida',
                            detail='A sessão anterior foi interrompida. O áudio disponível pode ser processado.'
                            WHERE id=? AND state IN ('gravando','processando','importando')""", (row["id"],))

    def save(self, mid, rows, duration):
        rows = sorted(rows, key=lambda x: (x["start"], x["end"]))
        context = self.call_context(mid)
        names = {}
        for row in rows:
            key = row["key"]
            if key not in names:
                names[key] = {"microfone": "Meu microfone", "remoto": context.get("remote") or "Chamada",
                              "incerta": "Voz a conferir",
                              "mic-incerta": "Microfone a conferir"}.get(key)
                if names[key] is None:
                    if key.startswith("mic-voz-"):
                        names[key] = f"Microfone {sum(x.startswith('mic-voz-') for x in names)}"
                    else:
                        names[key] = f"Pessoa {sum(x.startswith('voz-') for x in names)}"
        with self.connect(True) as conn:
            for table in ("note", "speech", "speaker"):
                conn.execute(f"DELETE FROM {table} WHERE meeting=?", (mid,))
            conn.executemany("INSERT INTO speaker VALUES(?,?,?)", [(mid, k, v) for k, v in names.items()])
            conn.executemany("INSERT INTO speech VALUES(?,?,?,?,?,?,?)", [
                (mid, i, r["key"], r["start"], r["end"], r["track"], r["text"])
                for i, r in enumerate(rows, 1)])
            conn.executemany("INSERT INTO speech_review VALUES(?,?,?,?)", [
                (mid, i, r["review"], r.get("alternative","")) for i,r in enumerate(rows,1) if r.get("review")])
            conn.executemany("INSERT INTO speech_evidence VALUES(?,?,?,?,?,?,?,?,?)", [
                (mid,i,r.get("raw_text",r["text"]),r.get("contextual",""),r.get("independent",""),
                 r.get("risk",""),0,int(bool(r.get("overlap"))),r.get("alternative",""))
                for i,r in enumerate(rows,1)])
            conn.executemany("INSERT INTO context_reading VALUES(?,?,?,?,?)", [
                (mid,i,r.get("independent_wide",""),r.get("whisper_wide",""),r.get("adjudication",""))
                for i,r in enumerate(rows,1) if r.get("independent_wide") or r.get("whisper_wide") or r.get("adjudication")])
            conn.executemany("INSERT OR IGNORE INTO voice_sample VALUES(?,?,?,?,?,?)", [
                (mid,r["key"],rank,r["track"],sample["start"],sample["end"])
                for r in rows for rank,sample in enumerate(r.get("voice_samples",[])[:2])])
            self._notes(conn, mid)
            conn.execute("UPDATE meeting SET state='pronta',duration=max(duration,?),detail=? WHERE id=?",
                         (duration, "" if rows else "Nenhuma fala detectada.", mid))

    @staticmethod
    def _notes(conn, mid):
        from notes import extract, pending_kind
        trusted = conn.execute("""SELECT u.seq,u.text FROM speech u LEFT JOIN speech_review v USING(meeting,seq)
            WHERE u.meeting=? AND v.seq IS NULL ORDER BY u.seq""", (mid,)).fetchall()
        conn.execute("DELETE FROM note WHERE meeting=?", (mid,))
        conn.executemany("INSERT INTO note VALUES(?,?,?,?,?)", [
            (mid, trusted[i-1]["seq"], kind, own, deadline) for i,kind,own,deadline in extract(trusted)])
        conn.execute("DELETE FROM pending_note WHERE meeting=?", (mid,))
        reviews = conn.execute("""SELECT u.seq,u.text,v.alternative,e.independent,e.contextual,v.reason,w.independent_wide,w.whisper_wide FROM speech u
            JOIN speech_review v USING(meeting,seq) LEFT JOIN speech_evidence e USING(meeting,seq)
            LEFT JOIN context_reading w USING(meeting,seq)
            WHERE u.meeting=?""",(mid,))
        for row in reviews:
            kind = pending_kind(row["text"], row["alternative"], row["independent"],row["contextual"],row["independent_wide"],row["whisper_wide"],reason=row["reason"])
            if kind:
                conn.execute("INSERT INTO pending_note VALUES(?,?,?)", (mid,row["seq"],kind))

    def confirm_speech(self, mid, seq, text):
        text = text.strip()
        if not text or len(text)>5000 or text == "[Fala a conferir]":
            raise ValueError("Confira o áudio e informe a fala.")
        _, spellings = vocabulary(self.call_context(mid).get("terms", []))
        text = apply_spellings(text, spellings)
        with self.connect(True) as c:
            c.execute("""INSERT OR IGNORE INTO speech_evidence(meeting,seq,raw_text,contextual,independent,risk,selected_alt)
                         SELECT u.meeting,u.seq,u.text,'','',v.reason,v.alternative FROM speech u JOIN speech_review v
                         USING(meeting,seq) WHERE u.meeting=? AND u.seq=?""", (mid,seq))
            if not c.execute("""DELETE FROM speech_review WHERE meeting=? AND seq=?
                    AND NOT EXISTS (SELECT 1 FROM dismissed_review WHERE meeting=? AND seq=?)""",
                    (mid,seq,mid,seq)).rowcount:
                raise ValueError("Este trecho já foi revisado.")
            c.execute("UPDATE speech SET text=? WHERE meeting=? AND seq=?", (text,mid,seq))
            c.execute("UPDATE speech_evidence SET verified=1 WHERE meeting=? AND seq=?", (mid,seq))
            self._learn_edit(c,mid,seq,text)
            self._notes(c, mid)

    def rename(self, mid, key, name):
        if "incerta" in key:
            raise ValueError("Esta voz reúne trechos ambíguos. Use Corrigir voz em uma fala.")
        name = name.strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Use um nome com até 100 caracteres.")
        with self.connect(True) as conn:
            if not conn.execute("UPDATE speaker SET name=? WHERE meeting=? AND key=?", (name, mid, key)).rowcount:
                raise ValueError("Voz desconhecida.")
            conn.execute("INSERT OR IGNORE INTO confirmed_speaker VALUES(?,?)", (mid,key))

    def edit_accepted(self, mid, seq, expected, new_text):
        text = new_text.strip()
        if not text or len(text)>5000 or text=="[Fala a conferir]":
            raise ValueError("Confira o áudio e informe a fala.")
        _, spellings = vocabulary(self.call_context(mid).get("terms", []))
        with self.connect(True) as c:
            c.execute("BEGIN IMMEDIATE")
            saved = c.execute("""SELECT text FROM speech WHERE meeting=? AND seq=? AND NOT EXISTS
                       (SELECT 1 FROM speech_review WHERE meeting=? AND seq=?)""", (mid,seq,mid,seq)).fetchone()
            if not saved or saved["text"] != expected:
                raise ValueError("O trecho mudou. Abra a fala novamente.")
            c.execute("""INSERT OR IGNORE INTO speech_evidence
                      (meeting,seq,raw_text,contextual,independent,risk) VALUES(?,?,?,'','','')""",
                      (mid,seq,expected))
            c.execute("UPDATE speech_evidence SET verified=1 WHERE meeting=? AND seq=?", (mid,seq))
            text=apply_spellings(text,spellings)
            c.execute("UPDATE speech SET text=? WHERE meeting=? AND seq=?", (text,mid,seq))
            self._learn_edit(c,mid,seq,text)
            self._notes(c,mid)

    def pending_count(self, mid):
        with self.connect() as c:
            return c.execute("""SELECT count(*) FROM speech_review LEFT JOIN dismissed_review d
                USING(meeting,seq) WHERE meeting=? AND d.seq IS NULL""",(mid,)).fetchone()[0]

    def last_dismissed(self,mid):
        with self.connect() as c:
            row=c.execute("SELECT seq FROM dismissed_review WHERE meeting=? ORDER BY rowid DESC LIMIT 1",(mid,)).fetchone()
            return row[0] if row else None

    def dismiss_review(self,mid,seq):
        with self.connect(True) as c:
            c.execute("INSERT OR IGNORE INTO dismissed_review(meeting,seq) VALUES(?,?)",(mid,seq))

    def restore_last(self,mid):
        with self.connect(True) as c:
            c.execute("""DELETE FROM dismissed_review WHERE rowid=(SELECT rowid FROM dismissed_review
                WHERE meeting=? ORDER BY rowid DESC LIMIT 1)""",(mid,))

    def meetings(self, offset=0, limit=100, ready_only=False, group=None):
        if not self.db.exists():
            return []
        filters = ["state='pronta'"] if ready_only else []
        params = []
        if group is not None:
            filters.append("fold(conversation_group)=?")
            params.append(folded(" ".join(group.split())))
        where = "WHERE " + " AND ".join(filters) if filters else ""
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                f"SELECT * FROM meeting {where} ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?",
                (*params, limit, offset))]

    def set_group(self, mid, name):
        if not isinstance(name, str):
            raise ValueError("Informe o nome do grupo.")
        name = " ".join(name.split())
        if name and (len(name) > 60 or not any(c.isalnum() for c in name)):
            raise ValueError("Use um nome de até 60 caracteres com letras ou números.")
        with self.connect(True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT conversation_group FROM meeting WHERE fold(conversation_group)=? LIMIT 1",
                (folded(name),)).fetchone()
            if existing:
                name = existing[0]
            if not conn.execute("UPDATE meeting SET conversation_group=? WHERE id=?", (name, mid)).rowcount:
                raise ValueError("Reunião desconhecida.")
        return name

    def assign(self, mid, seq, name):
        name = name.strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Use um nome com até 100 caracteres.")
        with self.connect(True) as conn:
            target = conn.execute("SELECT key FROM speaker WHERE meeting=? AND name=? AND key NOT LIKE '%incerta%' ORDER BY key LIMIT 1", (mid, name)).fetchone()
            key = target[0] if target else "manual-" + uuid.uuid4().hex
            if not target:
                conn.execute("INSERT INTO speaker VALUES(?,?,?)", (mid, key, name))
                conn.execute("INSERT INTO confirmed_speaker VALUES(?,?)", (mid,key))
            if not conn.execute("UPDATE speech SET key=? WHERE meeting=? AND seq=?", (key, mid, seq)).rowcount:
                raise ValueError("Trecho desconhecido.")

    def meeting(self, mid):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM meeting WHERE id=?", (mid,)).fetchone()
        if row is None:
            raise ValueError("Reunião desconhecida.")
        return dict(row)

    def rows(self, mid, offset=0, limit=200):
        with self.connect() as conn:
            return self._rows(conn, mid, offset, limit)

    @staticmethod
    def _rows(conn, mid, offset=0, limit=-1):
        return [dict(r) for r in conn.execute("""SELECT u.seq,u.start,u.end,u.key,s.name AS speaker,u.text,u.track,
                v.reason AS review_reason,coalesce(v.alternative,e.selected_alt) AS alternative,
                coalesce(e.raw_text,u.text) AS raw_text,e.contextual,e.independent,e.risk,
                coalesce(e.verified,0) AS verified, coalesce(e.overlap,0) AS overlap,
                (cs.key IS NOT NULL OR u.key LIKE 'manual-%') AS speaker_confirmed,
                coalesce(w.independent_wide,'') AS independent_wide,coalesce(w.whisper_wide,'') AS whisper_wide,
                coalesce(w.adjudication,'') AS adjudication
                FROM speech u JOIN speaker s USING(meeting,key)
                LEFT JOIN speech_review v USING(meeting,seq)
                LEFT JOIN speech_evidence e USING(meeting,seq)
                LEFT JOIN context_reading w USING(meeting,seq)
                LEFT JOIN confirmed_speaker cs ON cs.meeting=u.meeting AND cs.key=u.key
                WHERE u.meeting=? AND NOT EXISTS (SELECT 1 FROM dismissed_review d
                    WHERE d.meeting=u.meeting AND d.seq=u.seq)
                ORDER BY u.seq LIMIT ? OFFSET ?""", (mid, limit, offset))]

    def summary_enabled(self):
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM library_setting WHERE name='liquid_summary'").fetchone()
        return row is not None and row[0] == "1"

    def set_summary_enabled(self, enabled):
        with self.connect(True) as conn:
            conn.execute("""INSERT INTO library_setting VALUES('liquid_summary', ?)
                         ON CONFLICT(name) DO UPDATE SET value=excluded.value""", ("1" if enabled else "0",))

    @staticmethod
    def _summary_source(rows):
        # Updated speaker names can be resolved live. Text, assignment and clock
        # changes make the previous selection stale.
        keys = ("seq", "track", "start", "end", "key", "text")
        source = [[row[key] for key in keys] for row in rows]
        return hashlib.sha256(json.dumps(source, ensure_ascii=False).encode("utf-8")).hexdigest()

    def save_summary(self, mid, rows, ids):
        fingerprint = self._summary_source(rows)
        valid = {r["seq"] for r in rows if r["text"] and r["text"] != "[Fala a conferir]"}
        selection = sorted(valid.intersection(ids))
        with self.connect(True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._summary_source(self._rows(conn, mid)) != fingerprint:
                raise ValueError("A transcrição mudou. Gere o resumo novamente para usar as falas atualizadas.")
            conn.execute("""INSERT INTO meeting_summary VALUES(?,?,?)
                         ON CONFLICT(meeting) DO UPDATE SET source_hash=excluded.source_hash,
                         selection=excluded.selection""", (mid, fingerprint, json.dumps(selection)))

    def summary(self, mid, rows=None):
        with self.connect() as conn:
            conn.execute("BEGIN")
            saved = conn.execute("SELECT source_hash,selection FROM meeting_summary WHERE meeting=?", (mid,)).fetchone()
            if saved is None:
                return {"state": "none", "rows": []}
            if rows is None:
                rows = self._rows(conn, mid)
        if self._summary_source(rows) != saved["source_hash"]:
            return {"state": "stale", "rows": []}
        selected = set(json.loads(saved["selection"]))
        return {"state": "ready", "rows": [row for row in rows if row["seq"] in selected]}

    def samples(self, mid):
        with self.connect() as conn:
            result = {}
            for row in conn.execute("SELECT key,track,start,end FROM voice_sample WHERE meeting=? ORDER BY key,rank", (mid,)):
                result.setdefault(row["key"], []).append(dict(row))
            return result

    def notes(self, mid, offset=0, limit=200, include_pending=False):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("""WITH items AS (
                    SELECT meeting,seq,kind,deadline,owner_is_speaker,0 AS pending FROM note WHERE meeting=?
                    UNION ALL SELECT meeting,seq,kind,'',0,1 FROM pending_note WHERE meeting=? AND ?)
                SELECT n.seq,n.kind,n.deadline,u.start,u.end,u.track,s.name AS speaker,
                CASE WHEN n.owner_is_speaker AND (cs.key IS NOT NULL OR u.key LIKE 'manual-%') THEN s.name END AS owner,
                CASE WHEN n.pending THEN v.reason
                     WHEN n.owner_is_speaker AND cs.key IS NULL AND u.key NOT LIKE 'manual-%'
                     THEN 'Confirme o nome de quem assumiu a ação.' END AS pending_reason,
                n.pending AS text_pending,u.text,coalesce(e.raw_text,u.text) AS raw_text,
                coalesce(v.alternative,e.selected_alt) AS alternative,e.independent
                FROM items n JOIN speech u USING(meeting,seq) JOIN speaker s USING(meeting,key)
                LEFT JOIN confirmed_speaker cs ON cs.meeting=u.meeting AND cs.key=u.key
                LEFT JOIN speech_review v USING(meeting,seq) LEFT JOIN speech_evidence e USING(meeting,seq)
                WHERE NOT EXISTS (SELECT 1 FROM dismissed_review d WHERE d.meeting=n.meeting AND d.seq=n.seq)
                ORDER BY n.seq,n.kind LIMIT ? OFFSET ?""", (mid,mid,int(include_pending),limit,offset))]

    def search(self, query, speaker="", mid="", offset=0, limit=50):
        if not query.strip() and not speaker.strip():
            raise ValueError("Informe um texto ou nome para buscar.")
        if not self.db.exists():
            return []
        phrase = folded(query.strip())
        # Oral acronyms can be rendered with spaces even when a query uses a slash.
        parts = re.split(r"\s*[/‐‑–-]\s*", phrase)
        alternatives = [separator.join(parts) for separator in (" ", "")] if len(parts) > 1 and all(parts) else []
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("""SELECT m.id AS meeting_id,m.title,m.created,
                u.seq,u.start,u.end,s.name AS speaker,u.text,u.track,v.reason AS review_reason,
                (cs.key IS NOT NULL OR u.key LIKE 'manual-%') AS speaker_confirmed FROM speech u
                JOIN speaker s USING(meeting,key) JOIN meeting m ON m.id=u.meeting
                LEFT JOIN speech_review v ON v.meeting=u.meeting AND v.seq=u.seq
                LEFT JOIN confirmed_speaker cs ON cs.meeting=u.meeting AND cs.key=u.key
                WHERE (instr(fold(u.text),?)>0 OR instr(fold(u.text),?)>0 OR instr(fold(u.text),?)>0)
                AND instr(fold(s.name),?)>0 AND (?='' OR u.meeting=?)
                AND m.state='pronta' AND NOT EXISTS (SELECT 1 FROM dismissed_review d
                    WHERE d.meeting=u.meeting AND d.seq=u.seq) ORDER BY m.created DESC,u.seq LIMIT ? OFFSET ?""",
                (phrase, *(alternatives or [None, None]), folded(speaker.strip()), mid, mid, limit, offset))]
