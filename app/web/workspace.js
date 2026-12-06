"use strict";
(() => {
  const i18n = window.OutVoiceI18n;
  const {t, count, locale, speakerLabel, systemMessage} = i18n;
  const $ = id => document.getElementById(id);
  const app = document.querySelector(".app");
  const audio = $("audio");
  const channels = {microfone:"Microfone", chamada:"Chamada", arquivo:"Arquivo"};
  const languages = {en:"Inglês", pt:"Português", es:"Espanhol", auto:"Automático"};
  const icons = {
    settings:"M4 6h16M4 12h16M4 18h16M8 4v4m8 2v4m-6 2v4",
    panel:"M3 5h18v14H3z M9 5v14", compose:"M14 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8 M18 3l3 3-9 9-4 1 1-4z",
    search:"M17 17l4 4 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0", import:"M12 3v12 M7 10l5 5 5-5 M4 15v5h16v-5",
    plug:"M8 3v4m8-4v4M6 7h12v3a6 6 0 0 1-12 0z M12 16v5", library:"M3 6h6l2 2h10v11H3z",
    chevron:"M9 5l7 7-7 7", more:"M4 12h.5m7.25 0h.5m7.25 0h.5", play:"M7 4l13 8-13 8z", pause:"M7 5h3v14H7z M14 5h3v14h-3z",
    headphones:"M4 16v-4a8 8 0 0 1 16 0v4 M4 13h3v7H4z M17 13h3v7h-3z", down:"M5 9l7 7 7-7", sun:"M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4 M16.5 12a4.5 4.5 0 1 1-9 0 4.5 4.5 0 1 1 9 0",
    moon:"M20 15a8.5 8.5 0 0 1-11-11A9 9 0 1 0 20 15z", wave:"M3 10v4m4-7v10m5-14v18m5-14v10m4-7v4",
    mic:"M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3", users:"M3 20v-2c0-5 12-5 12 0v2m-2-13a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M17 4c4 0 4 7 0 7m1 3c3 .5 4 2 4 5",
    user:"M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21v-2c0-7 16-7 16 0v2", transcript:"M3 4h18v13H8l-5 4z M7 8h10m-10 5h7",
    notes:"M5 3h14v18H5z M8 8h8m-8 4h8m-8 4h5", clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2",
    calendar:"M3 5h18v16H3z M7 3v5m10-5v5M3 10h18", globe:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M3 12h18m-9-9c5 5 5 13 0 18-5-5-5-13 0-18z",
    filter:"M3 7h18M6 12h12m-8 5h4", edit:"M16 3l5 5-11 11-6 1 1-6z", copy:"M8 7h12v14H8z M16 3H4v14",
    restore:"M3 4v6h6 M4 10a8 8 0 1 1 1.5 9", close:"M6 6l12 12m0-12L6 18", stop:"M5 5h14v14H5z"
  };
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function icon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox","0 0 24 24"); svg.setAttribute("aria-hidden","true");
    const p = document.createElementNS(svg.namespaceURI,"path");
    p.setAttribute("d", icons[name] || icons.wave);
    if (name === "more") p.setAttribute("style","stroke-width:3.2");
    svg.append(p); return svg;
  }
  document.querySelectorAll("[data-icon]").forEach(n => n.append(icon(n.dataset.icon)));
  const state = {meetings:[], id:null, data:null, active:null, stage:null, status:{}, tab:"transcript",
    groupFilter:"all", modelConfig:null,
    pending:false, query:"", find:false, track:"", clipEnd:null, voiceRows:new Map()};
  function safeRead(key) { try { return localStorage.getItem(key); } catch { return null; } }
  function safeWrite(key,value) { try { localStorage.setItem(key,value); } catch {} }
  let toastTimeout, serial=0, loadVersion=0;
  const requests = new Map(), bridge = window.chrome?.webview;
  bridge?.addEventListener("message",event => {
    const response = event.data, request = requests.get(response?.id);
    if (!request) return;
    clearTimeout(request.timer); requests.delete(response.id);
    if (response.error) request.reject(new Error(systemMessage(String(response.error)))); else request.resolve(response.result);
  });
  function rpc(method,params={}) {
    if (!bridge) return Promise.reject(new Error(t("Abra o OutVoice pelo aplicativo do Windows.")));
    return new Promise((resolve,reject) => {
      const id = ++serial;
      const timer = setTimeout(() => {requests.delete(id); reject(new Error(t("O OutVoice demorou para responder.")));},method==="pickFile" ? 600000 : 90000);
      requests.set(id,{resolve,reject,timer});
      try { bridge.postMessage({id,method,params}); }
      catch (error) { clearTimeout(timer); requests.delete(id); reject(error); }
    });
  }
  function notify(message) {
    clearTimeout(toastTimeout); $("toast").textContent=systemMessage(String(message)); $("toast").hidden=false;
    toastTimeout=setTimeout(() => { $("toast").hidden=true; },4600);
  }
  const run = fn => (...args) => Promise.resolve().then(() => fn(...args)).catch(e=>notify(e.message || e));
  function button(label, glyph, fn, cls="secondary", onlyIcon=false) {
    const b=el("button",cls); b.type="button"; b.title=label; b.setAttribute("aria-label",label);
    if (glyph) b.append(icon(glyph));
    if (!onlyIcon) b.append(document.createTextNode(label));
    b.onclick=run(fn); return b;
  }
  function clock(sec) {
    const n=Math.floor(Math.max(0, Number(sec)||0)), pad=t=>String(t).padStart(2,"0");
    return (n>=3600 ? Math.floor(n/3600)+":" : "")+pad(Math.floor(n/60)%60)+":"+pad(n%60);
  }
  const fold = text => String(text||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
  const unidentified = key => !key || key.includes("incerta");
  function dateOf(m) { return new Date(m.created); }
  function dateLabel(m, options) { const d=dateOf(m); return Number.isNaN(+d) ? "" : d.toLocaleDateString(locale(),options); }
  function dayGroup(m) {
    const day=dateOf(m), now=new Date(), yesterday=new Date(); yesterday.setDate(now.getDate()-1);
    if (day.toDateString()===now.toDateString()) return t("Hoje");
    if (day.toDateString()===yesterday.toDateString()) return t("Ontem");
    return dateLabel(m,{day:"numeric",month:"short",year:day.getFullYear()!==now.getFullYear()?"numeric":undefined});
  }
  function groups() {
    return [...new Set(state.meetings.map(m=>m.conversation_group).filter(Boolean))]
      .sort((a,b)=>a.localeCompare(b,locale()));
  }
  function shelf() {
    const filter=$("groupFilter");
    const options=[["all",t("Todos os grupos")],["none",t("Sem grupo")],...groups().map(name=>["g:"+name,name])];
    filter.replaceChildren(...options.map(([value,label])=>new Option(label,value)));
    if (!options.some(([value])=>value===state.groupFilter)) state.groupFilter="all";
    filter.value=state.groupFilter;
    const visible=state.meetings.filter(m=>state.groupFilter==="all" ||
      state.groupFilter===(m.conversation_group ? "g:"+m.conversation_group : "none"));
    const items=document.createDocumentFragment(); let last="";
    for(const m of visible){
      const group=dayGroup(m);
      if(group!==last){items.append(el("div","day-group",group)); last=group;}
      const b=button(m.title,"wave",()=>selectMeeting(m.id),"shelf-row",true); b.append(el("span","title",m.title));
      b.setAttribute("aria-current",String(m.id===state.id));
      if(m.id===state.active) b.append(el("i","live-dot"));
      items.append(b);
    }
    if(!visible.length) items.append(el("div","day-group",state.meetings.length ? t("Nenhuma reunião neste filtro") : t("Nenhuma reunião salva")));
    $("shelf").replaceChildren(items);
  }
  $("groupFilter").onchange=event=>{state.groupFilter=event.target.value; shelf();};
  function compact(){return matchMedia("(max-width:720px)").matches;}
  function selectMeeting(id) {
    if(compact()) app.classList.add("collapsed");
    return refresh(id);
  }
  async function refresh(id) {
    const version=++loadVersion, lib=await rpc("list");
    if(version!==loadVersion) return;
    state.meetings=lib.meetings; state.active=lib.active; state.stage=lib.stage;
    const preferred=id || state.id || safeRead("voz.last");
    const selected=lib.meetings.find(m=>m.id===preferred) || lib.meetings[0], next=selected?.id||null;
    const detail=next ? await rpc("meeting",{id:next}) : null;
    if(version!==loadVersion) return;
    const changed=state.id!==next;
    if(changed){resetAudio(); Object.assign(state,{tab:"transcript",query:"",find:false,pending:false}); $("reader").scrollTop=0;}
    state.id=next; state.data=detail;
    if(next) safeWrite("voz.last",next);
    state.voiceRows=new Map();
    for(const r of detail?.rows||[]){
      if(unidentified(r.key)) continue;
      if(!state.voiceRows.has(r.key)) state.voiceRows.set(r.key,[]);
      state.voiceRows.get(r.key).push(r);
    }
    shelf(); render(); configurePlayer(); controls();
  }
  function controls(){
    const b=$("new"),live=state.stage==="gravando";
    b.lastElementChild.textContent=live?t("Encerrar gravação"):t("Nova gravação"); b.firstElementChild.replaceChildren(icon(live?"stop":"compose"));
    b.classList.toggle("live",live); b.disabled=!!state.stage&&!live; $("import").disabled=!!state.stage;
    $("find").disabled=!state.data?.rows.length; $("more").disabled=!state.id;
  }
  async function newCapture(){
    if(state.stage==="gravando"){const r=await rpc("stop",{id:state.active}); if(r.warning) notify(r.warning); await refresh(r.id);}
    else await window.VozesDialogs.setup(false);
  }
  function setTab(tab){state.tab=tab; state.find=tab==="transcript"&&state.find; render(); $("reader").scrollTop=0;}
  function info(text){return el("p","info-state",text);}
  function metaValue(glyph,text){const span=el("span");span.append(icon(glyph),document.createTextNode(text));return span;}
  function render(){
    const d=state.data, head=$("heading"), view=$("view"); head.replaceChildren(); view.replaceChildren();
    $("crumbTitle").textContent=d?.meeting.title||t("Reuniões");
    if(!d){
      const box=el("section","empty"), actions=el("div","actions");
      box.append(document.querySelector(".mark").cloneNode(true),el("h1","",t("Sua primeira reunião")),el("p","",t("Grave uma conversa ou importe um arquivo para começar.")));
      actions.append(button(t("Nova gravação"),"compose",newCapture,"primary"),button(t("Importar arquivo"),"import",()=>window.VozesDialogs.setup(true)));
      box.append(actions); view.append(box); return;
    }
    const m=d.meeting, meta=el("div","meta"); head.append(el("h1","",m.title),meta);
    const date=dateLabel(m,{day:"numeric",month:"short",year:"numeric"});
    if(date) meta.append(metaValue("calendar",date));
    if(m.duration>0) meta.append(metaValue("clock",m.duration>=60?Math.round(m.duration/60)+" min":Math.round(m.duration)+" s"));
    if(d.rows.length) meta.append(metaValue("users",count("{count} voz","{count} vozes",state.voiceRows.size)));
    if(languages[m.lang]) meta.append(metaValue("globe",t(languages[m.lang])));
    const group=button(m.conversation_group || t("Adicionar a grupo"),"library",()=>window.VozesDialogs.group(),"meeting-group");
    group.setAttribute("aria-label",m.conversation_group ? t("Alterar grupo: {group}",{group:m.conversation_group}) : t("Adicionar a grupo"));
    meta.append(group);
    if(m.state==="pronta" || m.state==="gravando" && m.id===state.active) {
      const assist=button(t("Me ajuda a responder"),"transcript",()=>window.VozesDialogs.assist(),"assist-action");
      head.append(assist);
    }
    if(m.state!=="pronta"){renderStage(); return;}
    const tabsbar=el("div","tabsbar"),tabs=el("nav","tabs"); tabs.setAttribute("aria-label",t("Seções da reunião"));
    for(const [key,label,glyph] of [["transcript",t("Transcrição"),"transcript"],["voices",t("Vozes"),"users"],["notes",t("Notas"),"notes"],["summary",t("Resumo"),"notes"]]){
      const b=button(label,glyph,()=>setTab(key),"tab"+(state.tab===key?" active":""));
      b.setAttribute("aria-pressed",String(state.tab===key)); tabs.append(b);
    }
    tabsbar.append(tabs);
    const reviewCount=d.rows.filter(r=>r.review_reason).length;
    if(state.tab==="transcript" && (reviewCount||state.pending)){
      const b=button(t("A revisar"),"filter",()=>{state.pending=!state.pending;render();},"pending-filter");
      b.append(el("b","",reviewCount)); b.setAttribute("aria-pressed",String(state.pending)); tabsbar.append(b);
    }
    head.append(tabsbar);
    if(state.tab==="voices") return renderVoices();
    if(state.tab==="notes") return renderNotes();
    if(state.tab==="summary") return renderSummary();
    if(state.find) addFind();
    renderTranscript();
  }
  function avatar(r){
    const unknown=unidentified(r.key),idx=Array.from(state.voiceRows.keys()).indexOf(r.key);
    const a=el("span","avatar "+(unknown?"unknown":r.track==="microfone"?"local":idx>1?"other":""));
    if(!r.speaker_confirmed) a.append(icon(unknown?"user":r.track==="microfone"?"mic":"wave"));
    else a.textContent=r.speaker.trim().split(/\s+/).slice(0,2).map(s=>s[0]).join("").toUpperCase();
    a.setAttribute("aria-hidden","true"); return a;
  }
  function highlighted(node,text,term){
    if(!term) {node.append(document.createTextNode(text));return;}
    const clean=fold(text), needle=fold(term); let start=0, pos=clean.indexOf(needle);
    if(!needle){node.append(document.createTextNode(text));return;}
    while(pos>=0){node.append(document.createTextNode(text.slice(start,pos)),el("mark","searchmatch",text.slice(pos,pos+needle.length))); start=pos+needle.length;pos=clean.indexOf(needle,start);}
    node.append(document.createTextNode(text.slice(start)));
  }
  function renderTranscript(){
    const query=state.find?state.query.trim():"";
    const rows=state.data.rows.filter(r=>(!state.pending||r.review_reason)&&(!query||fold(r.text+" "+speakerLabel(r)+" "+r.speaker).includes(fold(query))));
    if(state.pending){
      const priority=r=>/responsável|valor ou prazo|negação|eco/i.test(r.review_reason)?0:1;
      rows.sort((a,b)=>priority(a)-priority(b)||a.seq-b.seq);
    }
    const matches=$("matches"); if(matches) matches.textContent=count("{count} fala","{count} falas",rows.length);
    const out=document.createDocumentFragment(); let previous, group, body, chosen, length=0, size=0;
    for(const r of rows){
      if(!previous || unidentified(r.key) || previous.key!==r.key || previous.track!==r.track || r.seq!==previous.seq+1 || r.start-previous.end>2.5 || size>=4 || length+(r.text||"").length>365){
        group=el("article","turn"); const content=el("div"), by=el("div","byline"), tools=el("div","turn-tools");
        chosen={row:r}; const selected=chosen;
        by.append(el("span","",speakerLabel(r)),button(clock(r.start),null,()=>playClip(r.track,r.start,null),"stamp"));
        tools.append(button(t("Revisar trecho"),"edit",()=>window.VozesDialogs.review(selected.row),"icon-button",true),button(t("Corrigir voz deste trecho"),"user",()=>window.VozesDialogs.name(selected.row,"assign"),"icon-button",true));
        by.append(tools); body=el("p","turn-body");content.append(by,body);group.append(avatar(r),content);out.append(group);
        length=0;size=0;
      }
      const choice=chosen, speech=el("button","fragment"+(r.text==="[Fala a conferir]"?" clipped":""));speech.type="button";
      speech.dataset.seq=String(r.seq); speech.title=t("Revisar trecho · {time}",{time:clock(r.start)});
      highlighted(speech,!r.text || r.text==="[Fala a conferir]" ? t("[Fala a conferir]") : r.text,query);
      if(r.review_reason){const mark=el("i","flag");mark.setAttribute("role","img");mark.setAttribute("aria-label",t("A revisar"));speech.append(mark);}
      speech.onfocus=speech.onpointerenter=()=>{choice.row=r;};
      speech.onclick=run(()=>window.VozesDialogs.review(r));
      speech.oncontextmenu=e=>{e.preventDefault();choice.row=r;window.VozesDialogs.name(r,"assign");};
      if(size) body.append(document.createTextNode(" ")); body.append(speech);
      previous=r;length+=(r.text||"").length;size++;
    }
    if(!rows.length) out.append(info(query?t("Nenhuma fala encontrada."):state.pending?t("Todas as falas foram revisadas."):t("Nenhuma fala detectada nesta reunião.")));
    $("view").replaceChildren(out); markPlaying();
  }
  function addFind(){
    const bar=el("div","findrow"), input=el("input"); input.id="searchTerm";input.type="search";
    input.value=state.query; input.placeholder=t("Buscar texto ou pessoa…"); input.setAttribute("aria-label",t("Buscar texto ou pessoa na transcrição"));
    const matches=el("span");matches.id="matches";
    input.oninput=()=>{state.query=input.value;renderTranscript();};
    bar.append(icon("search"),input,matches,button(t("Fechar busca"),"close",closeFind,"icon-button",true));$("heading").append(bar);
  }
  function openFind(){if(!state.data?.rows.length) return;state.tab="transcript";state.find=true;render();$("searchTerm").focus();$("searchTerm").select();}
  function closeFind(){state.find=false;state.query="";render();$("find").focus();}
  function jumpTo(seq) {
    state.pending=false;state.find=false;state.query="";state.tab="transcript";render();
    const row=$("view").querySelector('[data-seq="'+Number(seq)+'"]');if(row){row.scrollIntoView({block:"center"});row.focus({preventScroll:true});}
  }
  function renderVoices(){
    const out=document.createDocumentFragment();
    for(const [key,rows] of state.voiceRows){
      const r=rows[0], item=el("section","voice-item"),head=el("div","voice-head");
      head.append(avatar(r),el("strong","",speakerLabel(r)),el("small","",count("{count} fala","{count} falas",rows.length)));
      head.append(button(r.speaker_confirmed?t("Editar nome"):t("Confirmar nome"),"edit",()=>window.VozesDialogs.name(r,"rename")));
      item.append(head);
      const sampleBar=el("div","actions sample-bar");
      const samples=state.data.samples[key] || [];
      for(const [i,sample] of samples.slice(0,2).entries()){
        if(state.data.tracks.some(t=>t.name===sample.track)) sampleBar.append(button(t("Amostra {number} · {time}",{number:i+1,time:clock(sample.start)}),"play",()=>playClip(sample.track,sample.start,sample.end),"secondary"));
      }
      if(sampleBar.children.length) item.append(sampleBar);
      out.append(item);
    }
    if(!state.voiceRows.size)out.append(info(t("Nenhuma voz identificada nesta reunião.")));
    const unassigned=state.data.rows.filter(r=>unidentified(r.key));
    if(unassigned.length){
      const details=el("details","unassigned"), list=el("ul");
      const label=count("{count} fala sem voz identificada","{count} falas sem voz identificada",unassigned.length);
      details.append(el("summary","",label),list);
      for(const r of unassigned){
        const item=el("li");
        item.append(button(clock(r.start)+" · "+(r.text==="[Fala a conferir]"?t(r.text):r.text),null,()=>jumpTo(r.seq),"fragment"));
        list.append(item);
      }
      out.append(details);
    }
    $("view").replaceChildren(out);
  }
  function renderNotes(){
    const out=document.createDocumentFragment();
    for(const n of state.data.notes){
      const item=el("article","note-item"),head=el("div","note-head");
      const source = state.data.rows.find(row => row.seq === n.seq);
      head.append(icon("notes"),el("strong","",t(n.kind)),el("small","",source ? speakerLabel(source) : n.speaker),button(clock(n.start),null,()=>playClip(n.track,n.start,n.end),"stamp"));
      item.append(head,el("p","",n.text));const actions=el("div","actions");
      actions.append(button(t("Ver fala de origem"),"transcript",()=>jumpTo(n.seq),"secondary"));
      for(const str of [n.owner&&t("Responsável · {value}",{value:n.owner}),n.deadline&&t("Prazo · {value}",{value:n.deadline}),systemMessage(n.pending_reason)]){
        if(str)actions.append(el("span","note-detail",str));
      }
      item.append(actions);out.append(item);
    }
    if(!state.data.notes.length)out.append(info(t("Nenhuma nota extraída desta reunião.")));
    $("view").replaceChildren(out);
  }
  function setModelStatus(config){
    state.modelConfig=config;
    if(state.tab==="summary"&&state.data?.meeting.state==="pronta") renderSummary();
  }

  function renderSummary(){
    const result=state.data.summary || {state:"none",rows:[]};
    const overall=state.status.summaryJob;
    const job=overall?.id===state.id?overall:null;
    const busy=overall?.state==="running";
    const available=state.modelConfig?.summaryEnabled && state.modelConfig?.summary?.installed;
    const tools=el("div","actions summary-tools");
    if(job?.state==="running") {
      const status=el("p","info-state",job.current?
        t("Analisando bloco {current} de {total}…",job):t("Carregando o Liquid na CPU…"));
      status.setAttribute("role","status");
      tools.append(status,button(t("Cancelar"),null,async()=>{await rpc("cancelSummary",{id:state.id});}));
    } else if(available) {
      const generate=button(result.state==="ready"?t("Refazer resumo"):t("Gerar resumo"),"notes",async()=>{
        state.status.summaryJob=await rpc("startSummary",{id:state.id});
        if(state.tab==="summary") renderSummary();
      },"primary");
      generate.disabled=!!state.active||busy;
      tools.append(generate);
    } else {
      tools.append(button(t("Configurar resumo local"),"settings",()=>window.VozesDialogs.models()));
    }
    const out=document.createDocumentFragment();
    out.append(tools);
    if(job?.state==="error") {
      const warning=info(systemMessage(job.message));
      warning.setAttribute("role","alert");
      out.append(warning);
    }
    if(result.state==="stale") out.append(info(t("A transcrição mudou. Gere o resumo novamente.")));
    else if(!result.rows.length&&job?.state!=="running") out.append(info(
      result.state==="ready"?t("Nenhum trecho foi selecionado."):t("O Liquid seleciona falas da transcrição para você conferir na origem.")));
    for(const row of result.rows) {
      const item=el("article","note-item"), head=el("div","note-head");
      head.append(icon("notes"),el("strong","",speakerLabel(row)),
        el("small","",t(channels[row.track]||row.track)),
        button(clock(row.start),null,()=>playClip(row.track,row.start,row.end),"stamp"));
      const quote=el("blockquote","summary-quote",row.text);
      const actions=el("div","actions");
      actions.append(button(t("Ver fala de origem"),"transcript",()=>jumpTo(row.seq),"secondary"));
      if(row.review_reason) actions.append(el("span","note-detail",t("Texto a conferir")));
      item.append(head,quote,actions);
      out.append(item);
    }
    $("view").replaceChildren(out);
  }

  function renderStage(){
    const d=state.data, m=d.meeting, live=m.id===state.active,stateName=live?state.stage:m.state;
    const box=el("section","stage"), names={gravando:t("Gravando"),processando:t("Processando reunião"),erro:t("Falha ao processar"),salva:t("Áudio salvo"),interrompida:t("Gravação interrompida"),importando:t("Importando arquivo")};
    box.append(el("h2","",names[stateName]||m.state));
    const desc=el("p","info-state",systemMessage(live?state.status.detail||m.detail:m.detail));desc.id="stageDetail";box.append(desc);
    if(m.capture_warning)box.append(el("p","warning",systemMessage(m.capture_warning)));
    if(live&&stateName==="gravando"){
      const meters=el("div","meters");
      for(const key of ["microfone","chamada"]){
        const label=el("label","meter",t(channels[key])),value=el("progress"),text=el("span");
        value.max=100;value.id="meter-"+key;text.id="level-"+key;label.append(value,text);meters.append(label);
      }
      const counter=el("p","stage-clock","00:00");counter.id="stageElapsed";
      const assist=el("p","info-state");assist.id="stageAssist";assist.hidden=true;assist.setAttribute("role","status");
      box.append(counter,meters,assist,button(t("Encerrar gravação"),"stop",newCapture,"primary"));
    } else if(["erro","salva","interrompida"].includes(m.state)){
      const retry=button(t("Processar novamente"),"restore",async()=>{
        let source=null;
        if(!d.tracks.length){source=await rpc("pickFile"); if(!source) return;}
        const result=await rpc("retry",{id:m.id,source});await refresh(result.id);
      }); retry.disabled=!!state.active;box.append(retry);
    }
    $("view").replaceChildren(box);updateStage();
  }
  function updateStage(){
    if(!state.id || state.id!==state.status.active) return;
    if($("stageDetail")&&state.status.detail) $("stageDetail").textContent=systemMessage(state.status.detail);
    if($("stageElapsed"))$("stageElapsed").textContent=clock(state.status.elapsed);
    const assist=$("stageAssist"), bound=state.status.boundAssist;
    if(assist){
      assist.hidden=!bound;
      if(bound){
        const messages={warming:"Preparando {provider} para a reunião…", ready:"{provider} pronto para responder.",
          error:"Não foi possível preparar {provider}.", idle:"Assistência vinculada a {provider}."};
        const label=t(messages[bound.state], {provider:bound.provider==="claude"?"Claude Code":"Codex"});
        if(assist.textContent!==label) assist.textContent=label;
      }
    }
    for(const key of ["chamada","microfone"]){
      const value=state.status.levels?.[key];if($("meter-"+key)&&Number.isFinite(value)){
        $("meter-"+key).value=Math.max(0,100+value);$("level-"+key).textContent=Math.round(value)+" dB";
      }
    }
  }
  let polling=false;
  async function poll(){
    if(polling||!bridge) return;polling=true;
    try{const current=await rpc("status"), changed=state.active!==current.active||state.stage!==current.stage;
      const previous=state.status.summaryJob, job=current.summaryJob;
      state.status=current;
      if(changed || (job?.id===state.id && job?.state==="done" && previous?.state==="running")) await refresh();
      else {
        updateStage();
        if(state.tab==="summary"&&state.data?.meeting.state==="pronta"&&JSON.stringify(previous)!==JSON.stringify(job)) renderSummary();
      }
    }catch{}finally{polling=false;}
  }
  function resetAudio(){audio.pause();audio.removeAttribute("src");audio.load();state.track="";state.clipEnd=null;}
  function duration(){return Number.isFinite(audio.duration)&&audio.duration>0?audio.duration:Number(state.data?.meeting.duration)||0;}
  function setTrack(track){
    if(track===state.track) return;
    audio.pause(); state.track=track;state.clipEnd=null;
    $("source").value=track;
    audio.src="https://media.outvoice.local/"+encodeURIComponent(state.id)+"/"+encodeURIComponent(track)+".wav";
    audio.preload="metadata";audio.load();drawWave();
  }
  function configurePlayer(){
    const tracks=state.data?.tracks||[],enabled=!!tracks.length&&state.data.meeting.state!=="gravando";
    $("playerArea").hidden=!enabled;
    if(!enabled){if(state.track)resetAudio();return;}
    const options=tracks.map(track=>{const op=el("option","",t(channels[track.name]||track.name));op.value=track.name;return op;});
    $("source").replaceChildren(...options);
    if(!tracks.some(t=>t.name===state.track))setTrack((tracks.find(t=>t.name==="chamada")||tracks[0]).name);
    $("source").value=state.track;updateTime();requestAnimationFrame(drawWave);
  }
  async function mediaReady(){
    if(audio.readyState>=1)return;
    if(audio.error)throw new Error(t("Não foi possível abrir esta faixa de áudio."));
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>finish(false),10000);
      const ready=()=>finish(true),error=()=>finish(false);
      const finish=ok=>{clearTimeout(timer);audio.removeEventListener("loadedmetadata",ready);audio.removeEventListener("error",error);
        if(ok)resolve();else reject(new Error(t("Não foi possível abrir esta faixa de áudio.")));};
      audio.addEventListener("loadedmetadata",ready);audio.addEventListener("error",error);
    });
  }
  let playVersion=0;
  async function playClip(track,start,end){
    if(!state.data?.tracks.some(t=>t.name===track) || state.data.meeting.state==="gravando") throw new Error(t("A faixa de áudio ainda não está disponível."));
    const version=++playVersion, id=state.id;setTrack(track);await mediaReady();
    if(version!==playVersion || id!==state.id || track!==state.track) return;
    audio.currentTime=Math.min(Math.max(0,Number(start)||0),duration());
    state.clipEnd=Number.isFinite(end) ? Math.max(audio.currentTime,Math.min(end,duration())) : null;
    await audio.play();updateTime();
  }
  let lastMarked=null;
  function markPlaying(){
    if(lastMarked){lastMarked.classList.remove("playing");lastMarked=null;}
    if(audio.paused||!state.data||state.tab!=="transcript")return;
    const t=audio.currentTime, r=state.data.rows.find(r=>r.track===state.track&&r.start<=t&&r.end>t);
    if(r){lastMarked=$("view").querySelector('[data-seq="'+Number(r.seq)+'"]');lastMarked?.classList.add("playing");}
  }
  function drawWave(){
    const cv=$("wave"), width=cv.clientWidth,height=cv.clientHeight;if(!width||!height)return;
    const dpr=window.devicePixelRatio||1, ctx=cv.getContext("2d");if(!ctx)return;
    const w=Math.round(width*dpr),h=Math.round(height*dpr);
    if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
    ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,width,height);
    const peaks=state.data?.tracks.find(t=>t.name===state.track)?.peaks||[], count=Math.max(1,Math.floor(width/4));
    const css=getComputedStyle(document.documentElement),played=css.getPropertyValue("--text"),rest=css.getPropertyValue("--faint");
    const fraction=(audio.currentTime||0)/(duration()||1);
    for(let i=0;i<count;i++){
      let peak=0;
      for(let j=Math.floor(i*peaks.length/count);j<Math.ceil((i+1)*peaks.length/count);j++) peak=Math.max(peak,peaks[j]||0);
      const bar=Math.max(2,Math.min(1,peak)*(height-4));
      ctx.fillStyle=i/count<fraction?played:rest;ctx.fillRect(i*4,(height-bar)/2,2,bar);
    }
  }
  function updateTime(){
    const current=audio.currentTime||0,total=duration();$("audioTime").textContent=clock(current)+" / "+clock(total);
    $("seek").max=String(total||1);$("seek").value=String(current);$("seek").setAttribute("aria-valuetext",clock(current));
    const paused=audio.paused, label=paused?t("Reproduzir áudio"):t("Pausar áudio");
    if($("play").title!==label || !$("play").firstChild){$("play").title=label;$("play").setAttribute("aria-label",label);$("play").replaceChildren(icon(paused?"play":"pause"));}
    drawWave();markPlaying();
  }
  audio.addEventListener("timeupdate",()=>{
    if(state.clipEnd!==null&&audio.currentTime>=state.clipEnd){const end=state.clipEnd;state.clipEnd=null;audio.pause();audio.currentTime=end;}
    updateTime();
  });
  for(const event of ["loadedmetadata","play","pause","ended","durationchange"])audio.addEventListener(event,updateTime);
  $("play").onclick=run(async()=>{state.clipEnd=null;playVersion++;if(audio.paused){await mediaReady();await audio.play();}else audio.pause();});
  $("source").onchange=run(async()=>{const pos=audio.currentTime,playing=!audio.paused,track=$("source").value,version=++playVersion;
    setTrack(track);await mediaReady();if(version!==playVersion||state.track!==track)return;audio.currentTime=Math.min(pos,duration());if(playing)await audio.play();updateTime();
  });
  $("seek").oninput=run(async e=>{const value=Number(e.target.value),version=++playVersion;state.clipEnd=null;await mediaReady();if(version===playVersion){audio.currentTime=Math.min(value,duration());updateTime();}});
  const speeds=[1,1.25,1.5,2,.75];
  function formatSpeed(){ $("speed").textContent=new Intl.NumberFormat(locale()).format(audio.playbackRate)+"×"; }
  $("speed").onclick=()=>{audio.defaultPlaybackRate=speeds[(speeds.indexOf(audio.playbackRate)+1)%speeds.length];audio.playbackRate=audio.defaultPlaybackRate;formatSpeed();};
  new ResizeObserver(drawWave).observe($("wave"));
  function closeMenu(){ $("menu").hidden=true;$("more").setAttribute("aria-expanded","false"); }
  function menu(){
    if(!$("menu").hidden){closeMenu();return;}
    const options=$("menu");options.replaceChildren();
    options.append(button(t("Atualizar reunião"),"restore",async()=>{closeMenu();await refresh();},""));
    if(state.data.rows.length){
      options.append(button(t("Copiar transcrição"),"copy",async()=>{
        closeMenu();const text=state.data.rows.map(r=>"["+clock(r.start)+"] "+r.speaker+" · "+r.text).join("\n");
        await rpc("copy",{text});notify(t("Transcrição copiada."));
      },""));
    }
    if(state.data.canRestore)options.append(button(t("Restaurar trecho descartado"),"restore",async()=>{
      closeMenu();await rpc("restore",{id:state.id});await refresh();notify(t("Trecho restaurado."));
    },""));
    options.append(button(t("Configuração MCP"),"plug",()=>{closeMenu();return window.VozesDialogs.mcp();},""));
    options.hidden=false;$("more").setAttribute("aria-expanded","true");options.querySelector("button")?.focus();
  }
  let resultIndex=0;
  function results(){
    const pattern=fold($("paletteInput").value.trim()),visible=state.meetings.filter(m=>
      fold(m.title).includes(pattern)||fold(m.conversation_group||"").includes(pattern));
    resultIndex=Math.min(Math.max(resultIndex,0),Math.max(0,visible.length-1));
    const list=$("paletteList");list.replaceChildren();
    visible.forEach((m,i)=>{
      const b=button(m.title,"wave",async()=>{$("palette").close();await selectMeeting(m.id);},"result",true);
      b.append(el("span","",m.title),el("small","",m.conversation_group||dateLabel(m,{day:"2-digit",month:"2-digit"})));b.classList.toggle("current",i===resultIndex);
      list.append(b);
    });
    if(!visible.length)list.append(el("p","",t("Nenhuma reunião encontrada.")));
    return visible.length;
  }
  function palette(){if($("palette").open)return;closeMenu();resultIndex=0;$("paletteInput").value="";results();$("palette").showModal();$("paletteInput").focus();}
  $("paletteInput").oninput=()=>{resultIndex=0;results();};
  $("paletteInput").onkeydown=e=>{
    if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();resultIndex+=e.key==="ArrowDown"?1:-1;results();$("paletteList").querySelector(".current")?.scrollIntoView({block:"nearest"});}
    else if(e.key==="Enter"){e.preventDefault();$("paletteList").querySelector(".current")?.click();}
  };
  $("closePalette").onclick=()=>$("palette").close();
  $("palette").addEventListener("click",e=>{if(e.target===$("palette") && !e.target.matches(":hover"))$("palette").close();});
  function applyTheme(theme){
    document.documentElement.dataset.theme=theme;$("theme").replaceChildren(icon(theme==="dark"?"sun":"moon"));
    if(bridge)rpc("appearance",{theme}).catch(()=>{});
    const label=theme==="dark"?t("Usar tema claro"):t("Usar tema escuro");$("theme").setAttribute("aria-label",label);$("theme").title=label;drawWave();
  }
  $("theme").onclick=()=>{const next=document.documentElement.dataset.theme==="dark"?"light":"dark";applyTheme(next);safeWrite("voz.theme",next);};
  applyTheme(safeRead("voz.theme")==="light"?"light":"dark");
  if(compact()||safeRead("voz.side")==="closed")app.classList.add("collapsed");
  $("collapse").onclick=()=>{app.classList.add("collapsed");if(!compact())safeWrite("voz.side","closed");$("expand").focus();};
  $("expand").onclick=()=>{app.classList.remove("collapsed");if(!compact())safeWrite("voz.side","open");$("collapse").focus();};
  document.addEventListener("click",e=>{
    if(!$("menu").hidden&&!$("menu").contains(e.target)&&!$("more").contains(e.target))closeMenu();
    if(compact()&&!app.classList.contains("collapsed")&&!$("sidebar").contains(e.target)&&!$("expand").contains(e.target)&&!e.target.closest("dialog"))app.classList.add("collapsed");
  });
  document.addEventListener("keydown",e=>{
    if(document.querySelector("dialog[open]"))return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"){e.preventDefault();palette();}
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="f"){e.preventDefault();openFind();}
    if(e.key==="Escape"){
      if(!$("menu").hidden){closeMenu();$("more").focus();}
      else if(state.find)closeFind();else if(compact())app.classList.add("collapsed");
    }
  });
  $("quick").onclick=palette;$("find").onclick=openFind;$("more").onclick=menu;
  $("new").onclick=run(newCapture);$("import").onclick=run(()=>window.VozesDialogs.setup(true));$("connection").onclick=run(()=>window.VozesDialogs.mcp());
  $("models").onclick=run(()=>window.VozesDialogs.models());
  function syncLocale(){
    if(bridge) rpc("setLocale",{locale:locale()}).catch(()=>{});
  }
  function setLocale(preference){
    i18n.setPreference(preference);
    syncLocale();
    closeMenu();
    shelf(); render(); configurePlayer(); controls(); formatSpeed();
    applyTheme(document.documentElement.dataset.theme);
  }
  window.VozesUI={rpc,notify,getMeeting:()=>state.data,position:()=>audio.currentTime,groups,refresh,playClip,unidentified,setModelStatus,setLocale};
  document.addEventListener("DOMContentLoaded",async()=>{
    i18n.setSystem();
    try { if(bridge) i18n.setSystem(await rpc("systemLocale")); } catch {}
    syncLocale();
    applyTheme(document.documentElement.dataset.theme);
    refresh().then(async()=>{
      try {
        const models=await rpc("models");
        if(models) setModelStatus(models);
        if(models && (!models.ready || models.summaryEnabled&&!models.summary?.installed)) await window.VozesDialogs.models(models);
      } catch(error) { notify(error.message || error); }
    }).catch(error=>{$("view").replaceChildren(info(error.message),button(t("Tentar novamente"),"restore",()=>refresh()));});
  },{once:true});
  setInterval(poll,1300);
})();
