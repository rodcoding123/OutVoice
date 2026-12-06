(() => {
  "use strict";

  const i18n = window.OutVoiceI18n;
  const {t, count, locale, speakerLabel, systemMessage} = i18n;
  let active;
  let nextId = 0;
  const ui = () => window.VozesUI;
  const id = () => "vz-dialog-" + (++nextId);
  const channels = {microfone: "Microfone", chamada: "Saída da chamada", arquivo: "Arquivo"};

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = "vz-" + className;
    if (text != null) node.textContent = String(text);
    return node;
  }

  function icon(kind) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "vz-icon");
    svg.setAttribute("viewBox", "0 0 20 20");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", kind === "close" ? "M5 5l10 10M15 5L5 15" : "M6 3.8v12.4L16 10Z");
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "1.6");
    path.setAttribute("stroke-linejoin", "round");
    path.setAttribute("stroke-linecap", "round");
    svg.append(path);
    return svg;
  }

  function button(label, style, onClick) {
    const node = el("button", "btn", label);
    if (style) node.classList.add("vz-" + style);
    node.type = "button";
    if (onClick) node.addEventListener("click", onClick);
    return node;
  }

  function field(label, control) {
    control.id = id();
    const caption = el("label", "label", label);
    caption.htmlFor = control.id;
    const group = el("div", "field");
    group.append(caption, control);
    return group;
  }

  function check(label, checked) {
    const wrap = el("label", "check");
    const input = el("input");
    input.type = "checkbox";
    input.checked = checked;
    wrap.append(input, el("span", null, label));
    return {wrap, input};
  }

  function select(options) {
    const control = el("select", "select");
    for (const [value, label] of options) {
      const opt = el("option", null, label);
      opt.value = String(value);
      control.add(opt);
    }
    return control;
  }

  const providerName = provider => provider === "claude" ? "Claude Code" : "Codex";
  const bindingLabel = binding => [binding.client, binding.project, providerName(binding.provider)].filter(Boolean).join(" · ");

  function clock(seconds) {
    const time = Math.max(0, Math.floor(Number(seconds) || 0));
    const pad = n => String(n).padStart(2, "0");
    if (time >= 3600) return Math.floor(time / 3600) + ":" + pad(Math.floor(time / 60) % 60) + ":" + pad(time % 60);
    return pad(Math.floor(time / 60)) + ":" + pad(time % 60);
  }

  function modal(title, variant) {
    if (active?.open) return null;
    const opener = document.activeElement;
    const dialog = el("dialog", "dialog");
    if (variant) dialog.classList.add("vz-" + variant);
    const form = el("form", "form");
    const head = el("header", "head");
    const heading = el("h2", null, title);
    heading.id = id();
    dialog.setAttribute("aria-labelledby", heading.id);
    const close = button("", "quiet", () => dialog.close());
    close.classList.add("vz-close");
    close.setAttribute("aria-label", t("Fechar"));
    close.append(icon("close"));
    const body = el("div", "content");
    const footer = el("footer", "footer");
    const status = el("p", "status");
    status.hidden = true;
    head.append(heading, close);
    body.append(status);
    form.append(head, body, footer);
    dialog.append(form);
    document.body.append(dialog);
    active = dialog;
    let busy = false;
    let submit;
    function message(msg, error = false) {
      status.setAttribute("role", error ? "alert" : "status");
      status.textContent = msg;
      status.hidden = !msg;
      if (error) status.scrollIntoView({block: "nearest"});
    }
    async function act(task) {
      if (busy || !dialog.open) return;
      busy = true;
      const focused = document.activeElement;
      const controls = Array.from(dialog.querySelectorAll("button, input, textarea, select"))
        .filter(node => !node.disabled);
      controls.forEach(node => { node.disabled = true; });
      form.setAttribute("aria-busy", "true");
      message("");
      try {
        await task();
      } catch (error) {
        message(error?.message || String(error), true);
      } finally {
        busy = false;
        controls.forEach(node => { node.disabled = false; });
        form.removeAttribute("aria-busy");
        if (dialog.open && focused instanceof HTMLElement && focused.isConnected) focused.focus({preventScroll:true});
      }
    }
    dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
    dialog.addEventListener("close", () => {
      if (active === dialog) active = null;
      dialog.remove();
      if (opener instanceof HTMLElement && opener.isConnected && !opener.disabled) opener.focus({preventScroll:true});
    }, {once:true});
    form.addEventListener("submit", event => {
      event.preventDefault();
      if (submit) act(submit);
    });
    dialog.showModal();
    const s = {
      dialog, body, footer, act, message,
      add(...nodes) { status.before(...nodes); },
      save(label, action) {
        submit = action;
        const commit = button(label, "primary");
        commit.type = "submit";
        footer.append(commit);
        return commit;
      },
      cancel() { footer.append(button(t("Cancelar"), "quiet", () => dialog.close())); },
      async done(meetingId, notification) {
        dialog.close();
        try { await ui().refresh(meetingId); }
        catch (error) { ui().notify(error?.message || String(error)); return; }
        if (notification) ui().notify(notification);
      }
    };
    return s;
  }

  function play(s, row, track, label, exact = false) {
    const listen = button(label, "", async () => {
      try { await ui().playClip(track, row.start, exact ? row.end : Math.max(row.start + .4, row.end + .12)); }
      catch (error) { s.message(error?.message || String(error), true); }
    });
    listen.prepend(icon("play"));
    return listen;
  }

  function today() {
    const date = new Intl.DateTimeFormat(locale(), {dateStyle:"short", timeStyle:"short"}).format(new Date());
    return t("Reunião de {date}", {date});
  }

  async function setup(importing = false) {
    const modelState=await ui().rpc("models");
    if(modelState && !modelState.coreReady) return models(modelState);
    const s = modal(importing ? t("Importar reunião") : t("Nova gravação"), "setup");
    if (!s) return;
    s.message(importing ? t("Carregando opções de importação…") : t("Buscando dispositivos de áudio…"));
    let data;
    try { data = await ui().rpc("setup", {importing: Boolean(importing)}); }
    catch (error) { if (s.dialog.open) s.message(error?.message || String(error), true); return; }
    if (!s.dialog.open) return;
    s.message("");
    const plan = importing ? null : data.plan || data.previous;
    const previous = Boolean(!data.plan && data.previous);
    let standard = importing ? "" : today();
    let source = null;
    const title = el("input", "entry");
    title.type = "text";
    title.maxLength = 180;
    title.required = true;
    title.autocomplete = "off";
    title.value = standard;
    const language = select([["pt",t("Português")],["auto",t("Detectar automaticamente")],["en",t("Inglês")],["es",t("Espanhol")]]);
    if (importing) {
      const file = el("span", "file", t("Nenhum arquivo selecionado"));
      const pick = button(t("Escolher arquivo"), "", () => s.act(async () => {
        const path = await ui().rpc("pickFile");
        if (!path) return;
        const base = path.split(/[\\/]/).pop();
        const stem = base.replace(/\.[^.]+$/, "") || base;
        if (!title.value.trim() || title.value === standard) title.value = stem;
        standard = stem;
        source = path;
        file.textContent = base;
        file.title = path;
        commit.disabled = false;
      }));
      const files = el("div", "section");
      const row = el("div", "row");
      row.append(pick, file);
      files.append(el("span", "label", t("Arquivo de áudio ou vídeo")), row);
      s.add(files);
    }
    s.add(field(t("Nome da reunião"), title));
    let using;
    let group;
    if (plan) {
      const settings = el("div", "settings");
      using = check(previous ? t("Reutilizar último briefing") : t("Usar briefing do Codex"), !previous);
      const facts = [plan.title, plan.remote, plan.client, plan.project].filter(Boolean);
      if (Array.isArray(plan.terms)) facts.push(count("{count} termo", "{count} termos", plan.terms.length));
      const learned = Object.keys(plan.learned_spellings || {}).length;
      if (learned) facts.push(count("{count} grafia aprendida", "{count} grafias aprendidas", learned));
      const detail = el("p", "help", facts.join(" · "));
      detail.classList.add("vz-plan");
      settings.append(using.wrap, detail);
      if (plan.remote) {
        group = check(t("Há mais de uma pessoa na saída da chamada"), false);
        settings.append(group.wrap);
      }
      function applyPlan() {
        const enabled = using.input.checked;
        if (title.value === standard || title.value === plan.title) title.value = enabled ? plan.title : standard;
        language.value = enabled ? plan.lang : "pt";
        language.disabled = enabled;
        if (group) group.wrap.hidden = !enabled;
      }
      using.input.addEventListener("change", applyPlan);
      applyPlan();
      s.add(settings);
    }
    s.add(field(t("Idioma da conversa"), language));
    let assistChoice;
    const bindings = data.assistBindings || [];
    if (!importing && bindings.length) {
      assistChoice = select([["auto", t("Usar vínculo do briefing")], ["", t("Sem vínculo nesta gravação")],
        ...bindings.map(binding => [binding.id, bindingLabel(binding)])]);
      const hint = el("p", "help");
      function describeBinding() {
        const chosen = assistChoice.value === "auto" ? (using?.input.checked ? plan.assistBinding : null)
          : bindings.find(binding => binding.id === assistChoice.value);
        hint.textContent = chosen ? t("O OutVoice vai preparar {binding} ao começar.", {binding: bindingLabel(chosen)})
          : assistChoice.value === "auto" ? t("Ative um briefing vinculado ou escolha um cliente ou projeto.") : "";
        hint.hidden = !hint.textContent;
      }
      assistChoice.addEventListener("change", describeBinding);
      using?.input.addEventListener("change", describeBinding);
      s.add(field(t("Vínculo de assistência"), assistChoice), hint);
      describeBinding();
    }
    let mic, output, personal;
    if (!importing) {
      const mics = data.mics || [], outputs = data.outputs || [];
      mic = select(mics.map(d => [d.index,d.name]));
      output = select(outputs.map(d => [d.index,d.name.replace(/\s*\[Loopback\]\s*$/i,"")]));
      if (!mics.length) mic.append(el("option", null, t("Nenhum microfone disponível")));
      if (!outputs.length) output.append(el("option", null, t("Nenhuma saída disponível")));
      mic.disabled = !mics.length;
      output.disabled = !outputs.length;
      personal = check(t("Só eu falo neste microfone"), true);
      s.add(field(t("Microfone"), mic), field(t("Saída usada pela chamada"), output), personal.wrap);
      s.add(el("p","help",t("A gravação inclui o áudio reproduzido nessa saída. Avise os participantes.")));
      if (!mics.length || !outputs.length) {
        s.message(t("Conecte um microfone e uma saída de áudio ao Windows. Depois, abra a gravação novamente."), true);
      }
    }
    s.cancel();
    const commit = s.save(importing ? t("Importar e processar") : t("Iniciar gravação"), async () => {
      if (importing && !source) throw Error(t("Escolha um arquivo de áudio ou vídeo."));
      const name = title.value.trim();
      if (!name) throw Error(t("Informe o nome da reunião."));
      const usePlan = Boolean(using?.input.checked);
      s.message(importing ? t("Iniciando importação…") : t("Abrindo os dispositivos…"));
      const result = await ui().rpc("start", {
        title:name, lang:language.value, source, mic:mic ? Number(mic.value) : null,
        output:output ? Number(output.value) : null, planId:usePlan ? plan.id : null,
        previous:usePlan && previous, personal:Boolean(personal?.input.checked),
        group:Boolean(usePlan && group?.input.checked),
        assistBindingId:assistChoice && assistChoice.value !== "auto" ? assistChoice.value : null
      });
      await s.done(result.id);
    });
    commit.disabled = importing ? !source : (mic.disabled || output.disabled);
    if (importing) s.body.querySelector("button")?.focus();
    else { title.focus(); title.select(); }
  }

  function review(row) {
    const data = ui().getMeeting();
    if (!row || !data?.meeting) return;
    const s = modal(t("Conferir fala"), "review");
    if (!s) return;
    const mid = data.meeting.id;
    const meta = [clock(row.start) + " – " + clock(row.end),t(channels[row.track] || row.track),speakerLabel(row)];
    if (row.overlap) meta.push(t("Vozes simultâneas"));
    s.add(el("p","meta",meta.filter(Boolean).join(" · ")));
    if (row.review_reason || row.risk) s.add(el("p","note",systemMessage(row.review_reason || row.risk)));
    const controls = el("div","row");
    controls.append(play(s,row,row.track,t("Ouvir áudio original")));
    if (row.track === "microfone" && data.tracks?.some(t => t.name === "chamada")) {
      controls.append(play(s,row,"chamada",t("Ouvir saída no mesmo horário")));
    }
    s.add(controls);
    const readings = [["Whisper",row.raw_text || t("Sem leitura neste trecho")],[t("Com contexto"),row.contextual],
      ["Parakeet",row.independent],[t("Parakeet · janela maior"),row.independent_wide],[t("Whisper · janela maior"),row.whisper_wide],
      [t("Revisão"),row.adjudication]];
    if (row.alternative && !readings.some(([,value]) => value === row.alternative)) readings.push([t("Alternativa"),row.alternative]);
    const evidence = el("dl","evidence");
    evidence.setAttribute("aria-label",t("Leituras do trecho"));
    for (const [label, value] of readings) {
      if (!value) continue;
      const line = el("div","reading");
      line.append(el("dt",null,label),el("dd",null,value));
      evidence.append(line);
    }
    s.add(evidence);
    const edit = el("textarea","editor");
    edit.rows = 3;
    edit.maxLength = 5000;
    edit.required = true;
    edit.value = row.text === "[Fala a conferir]" ? "" : (row.text || "");
    const editField = field(t("Texto que você ouviu"),edit);
    if (row.alternative) {
      const bar = el("div","row");
      bar.classList.add("vz-editor-actions");
      bar.append(editField.firstElementChild,button(t("Usar alternativa"),"quiet",() => {
        edit.value = row.alternative;
        edit.focus();
      }));
      editField.prepend(bar);
    }
    s.add(editField);
    if (row.review_reason) {
      const discard = button(t("Descartar eco ou ruído"),"quiet",() => s.act(async () => {
        await ui().rpc("dismiss",{id:mid,seq:row.seq});
        await s.done(mid,t("Trecho descartado."));
      }));
      discard.classList.add("vz-discard");
      s.footer.append(discard);
    }
    s.cancel();
    s.save(t("Confirmar fala"),async () => {
      const text = edit.value.trim();
      if (!text || text === "[Fala a conferir]") throw Error(t("Informe o texto que você ouviu."));
      await ui().rpc("review",{id:mid,seq:row.seq,text,expected:row.text});
      await s.done(mid,t("Fala confirmada."));
    });
    controls.firstElementChild.focus();
  }

  function name(row, mode = "assign") {
    const data = ui().getMeeting();
    if (!row || !data?.meeting) return;
    const rename = mode === "rename";
    const unidentified = ui().unidentified(row.key);
    if (rename && unidentified) {
      ui().notify(t("Atribua a pessoa em uma fala específica desta voz incerta."));
      return;
    }
    const s = modal(rename ? t("Nomear voz") : t("Atribuir falante"),"name");
    if (!s) return;
    const mid = data.meeting.id;
    if (rename) {
      const total = (data.rows || []).filter(r => r.key === row.key).length;
      s.add(el("p","help",speakerLabel(row,"Voz selecionada") + " · " + count("{count} fala nesta reunião", "{count} falas nesta reunião",total)));
      const samples = data.samples?.[row.key] || [];
      if (samples.length) {
        const audio = el("div","row");
        for (const [n,sample] of samples.slice(0,2).entries()) audio.append(play(s,sample,sample.track,t("Ouvir amostra {number}",{number:n+1}),true));
        s.add(audio);
      }
    } else {
      s.add(el("p","meta",[clock(row.start) + " – " + clock(row.end),t(channels[row.track] || row.track)].join(" · ")));
      if (row.text) s.add(el("p","note",row.text==="[Fala a conferir]"?t(row.text):row.text));
    }
    const input = el("input","entry");
    input.type = "text";
    input.maxLength = 100;
    input.required = true;
    input.value = unidentified ? "" : row.speaker ? speakerLabel(row) : "";
    const existing = new Set((data.rows || []).filter(r => r.speaker_confirmed).map(r => r.speaker).filter(Boolean));
    if (existing.size) {
      const list = el("datalist");
      list.id = id();
      for (const n of existing) { const option = el("option"); option.value = n; list.append(option); }
      input.setAttribute("list",list.id);
      s.add(list);
    }
    s.add(field(rename ? t("Nome desta pessoa na reunião") : t("Quem falou neste trecho?"),input));
    s.cancel();
    s.save(rename ? t("Confirmar nome") : t("Atribuir falante"), async () => {
      const value = input.value.trim();
      if (!value) throw Error(t("Informe o nome da pessoa."));
      await ui().rpc(rename ? "rename" : "assign",rename ? {id:mid,key:row.key,name:value} : {id:mid,seq:row.seq,name:value});
      await s.done(mid,rename ? t("Nome confirmado.") : t("Falante atualizado."));
    });
    input.focus();
    input.select();
  }

  function group() {
    const meeting=ui().getMeeting()?.meeting;
    if (!meeting) return;
    const s=modal(t("Grupo da reunião"));
    if (!s) return;
    const input=el("input","entry");
    input.maxLength=60;
    input.placeholder=t("Ex.: Leads, Devs ou Marketing");
    input.value=meeting.conversation_group||"";
    const existing=el("datalist");
    existing.id=id();
    for (const name of ui().groups()) existing.append(new Option(name,name));
    input.setAttribute("list",existing.id);
    s.add(field(t("Escolha ou crie um grupo"),input),existing);
    async function save(name) {
      const saved=await ui().rpc("setGroup",{id:meeting.id,name});
      await s.done(meeting.id,saved ? t("Grupo atualizado.") : t("Reunião sem grupo."));
    }
    if (meeting.conversation_group) s.footer.append(button(t("Remover grupo"),"quiet",()=>s.act(()=>save(""))));
    s.cancel();
    s.save(t("Salvar"),()=>save(input.value.trim()));
    input.focus();
    input.select();
  }

  async function models(initial, draft) {
    if(active?.open) return;
    const current=draft?.status || initial || await ui().rpc("models");
    const s=modal(initial ? t("Preparar o OutVoice") : t("Configurações"),"model-setup");
    if(!s) return;
    const disk=el("p","help"), cards=el("ul","model-list");
    const meter=el("progress","model-progress");
    meter.setAttribute("aria-label",t("Instalação dos modelos"));
    const detail=el("p","help");
    detail.setAttribute("role","status");
    const liquid=check(t("Ativar resumo local com o Liquid"),draft?.choice ?? Boolean(current.summaryEnabled));
    const optional=el("section","summary-option");
    const optionalInfo=el("p","help");
    optional.append(liquid.wrap,optionalInfo);
    optional.hidden=!current.summary?.available;
    const interfaceLanguage=select([["auto",t("Idioma do Windows")],...Object.entries(i18n.locales)]);
    interfaceLanguage.value=i18n.preference();
    s.add(field(t("Idioma da interface"),interfaceLanguage));
    if (!initial) {
      const actions = el("div", "row");
      actions.append(button(t("Vínculos de assistência"), "", () => {
        s.dialog.addEventListener("close", () => editAssistBindings().catch(error => ui().notify(error.message)), {once: true});
        s.dialog.close();
      }));
      s.add(actions);
    }
    s.add(el("p","help",t("Instale os modelos para transcrever e separar as vozes no computador.")),
      disk,optional,cards,meter,detail);
    const close=button(t("Fechar"),"quiet",()=>s.dialog.close());
    s.footer.append(close);
    let poll, latest=current;
    const bytes=n=>new Intl.NumberFormat(locale(),{maximumFractionDigits:2}).format(n>=1e9?n/1e9:n/1e6)+(n>=1e9?" GB":" MB");
    const commit=s.save(t("Instalar todos os modelos"),async()=>{
      const result=await ui().rpc("installModels",{includeSummary:liquid.input.checked});
      render(result);
      ui().setModelStatus(result);
      await update();
    });
    function render(status) {
      latest=status;
      const choice=liquid.input.checked, model=status.summary||{};
      const required=choice ? model.withVoiceRequired : status.required;
      const download=status.download+(choice?(model.download||0):0);
      const installed=status.installedBytes+(choice?(model.bytes||0):0);
      const needsModels=!status.ready||choice&&!model.installed;
      const summary=[t("{size} instalados ao concluir",{size:bytes(installed)}),t("{size} livres",{size:bytes(status.free)})];
      if(download) summary.unshift(t("{size} para baixar",{size:bytes(download)}));
      if(required) summary.push(t("{size} necessários durante a instalação",{size:bytes(required)}));
      disk.textContent=summary.join(" · ");
      optionalInfo.textContent=[t("LFM2.5 1.2B Instruct em 4 bits · {size} com o runtime · CPU só ao gerar um resumo.",{size:bytes(model.bytes||0)}),
        model.installed?t("Arquivos instalados."):model.download?t("Download adicional de {size}.",{size:bytes(model.download)}):""].filter(Boolean).join(" ");
      liquid.input.disabled=status.running;
      cards.replaceChildren(...status.models.map(model=>{
        const row=el("li","model-card");
        const title=el("div","model-title");
        title.append(el("strong",null,model.name),el("span",null,bytes(model.bytes)));
        row.append(title,el("div","help",t(model.purpose)),el("div","model-config",
          t(model.config)+(model.installed?" · "+t("Disponível"):"")));
        return row;
      }));
      meter.hidden=!status.running;
      if(status.running&&status.progress) {
        meter.max=status.progress.total;
        meter.value=status.progress.received;
      } else meter.removeAttribute("value");
      detail.textContent=status.running ? (systemMessage(status.detail) || t("Verificando os arquivos locais antes do download…")) :
        !needsModels ? t("Os modelos selecionados estão disponíveis.") : status.failed ?
          (systemMessage(status.detail) || t("A instalação parou. Tente novamente para aproveitar os arquivos já verificados.")) :
          required>status.free ? t("Libere espaço para baixar e extrair os modelos.") : "";
      commit.textContent=needsModels ? (choice ? t("Instalar modelos selecionados") : t("Instalar todos os modelos")) :
        t("Salvar configurações");
      commit.hidden=status.running || !needsModels && choice===Boolean(status.summaryEnabled);
      commit.disabled=status.running || required>status.free;
      close.textContent=needsModels?t("Fechar"):t("Concluir");
    }
    async function update() {
      if(!s.dialog.open) return;
      try {
        const status=await ui().rpc("models");
        if(!s.dialog.open) return;
        render(status);
        ui().setModelStatus(status);
        if(status.running) poll=setTimeout(update,1100);
      } catch(error) { s.message(error.message,true); }
    }
    s.dialog.addEventListener("close",()=>clearTimeout(poll),{once:true});
    interfaceLanguage.addEventListener("change",()=>{
      ui().setLocale(interfaceLanguage.value);
      const next={status:latest,choice:liquid.input.checked};
      s.dialog.addEventListener("close",()=>models(initial,next).catch(error=>ui().notify(error.message)),{once:true});
      s.dialog.close();
    });
    liquid.input.addEventListener("change",()=>{
      if(latest.running) liquid.input.checked=Boolean(latest.summaryEnabled);
      render(latest);
    });
    render(current);
    if(draft) interfaceLanguage.focus();
    if(current.running) await update();
  }

  async function mcp() {
    const s = modal(t("Conectar IA via MCP"),"mcp");
    if (!s) return;
    s.message(t("Lendo a configuração local…"));
    let data;
    try { data = await ui().rpc("mcp"); }
    catch (error) { if (s.dialog.open) s.message(error?.message || String(error),true); return; }
    if (!s.dialog.open) return;
    s.message("");
    const text = JSON.stringify(data.config,null,2);
    s.add(el("p","help",t("Adicione este servidor à configuração MCP do seu cliente de IA para consultar falas e atas e preparar a próxima reunião. A conexão usa stdio.")));
    const code = el("pre","code",text);
    code.tabIndex = 0;
    code.setAttribute("aria-label",t("Configuração JSON do servidor OutVoice"));
    s.add(code);
    s.footer.append(button(t("Fechar"),"quiet",() => s.dialog.close()));
    const copy = button(t("Copiar configuração"),"primary",() => s.act(async () => {
      await ui().rpc("copy",{text});
      copy.textContent = t("Copiado");
      s.message(t("Configuração copiada."));
    }));
    s.footer.append(copy);
    copy.focus();
  }

  const assistSessions = new Map();

  async function editAssistBindings() {
    const context = ui().getMeeting()?.context || {};
    const bindings = await ui().rpc("assistBindings");
    const s = modal(t("Vínculos de assistência"));
    if (!s) return;
    const list = select([["", t("Novo vínculo")], ...bindings.map(binding => [binding.id, bindingLabel(binding)])]);
    const client = el("input", "entry");
    client.maxLength = 100;
    client.required = true;
    const project = el("input", "entry");
    project.maxLength = 100;
    const provider = select([["codex", "Codex"], ["claude", "Claude Code"]]);
    const session = el("input", "entry");
    session.maxLength = 64;
    session.required = true;
    session.autocomplete = "off";
    const warm = check(t("Pré-aquecer o contexto do Claude Code"), false);
    const warmHelp = el("p", "help", t("Faz uma chamada à IA antes da pergunta, usando a sessão escolhida. A transcrição só é enviada quando você pede a sugestão."));
    const remove = button(t("Remover vínculo"), "quiet", () => s.act(async () => {
      const id = list.value;
      if (id) await ui().rpc("removeAssistBinding", {id});
      await s.done(undefined, t("Vínculo removido."));
    }));
    function updateProvider() {
      warm.wrap.hidden = warmHelp.hidden = provider.value !== "claude";
    }
    function load() {
      const binding = bindings.find(item => item.id === list.value);
      client.value = binding?.client || context.client || "";
      project.value = binding ? binding.project : context.project || "";
      client.readOnly = project.readOnly = Boolean(binding);
      provider.value = binding?.provider || "codex";
      session.value = binding?.session || "";
      warm.input.checked = Boolean(binding?.prime);
      remove.hidden = !binding;
      updateProvider();
    }
    const sameScope = bindings.find(item => item.client === context.client && item.project === (context.project || ""));
    if (sameScope) list.value = sameScope.id;
    list.addEventListener("change", load);
    provider.addEventListener("change", updateProvider);
    s.add(el("p", "help", t("Ao iniciar uma gravação vinculada, o OutVoice prepara a sessão e a transcrição ao vivo. Deixe o projeto em branco para usar o vínculo em todo o cliente.")),
      field(t("Vínculo de assistência"), list), field(t("Cliente do vínculo"), client),
      field(t("Projeto do vínculo (opcional)"), project), field(t("Provedor de IA"), provider),
      field(t("ID da sessão existente"), session), warm.wrap, warmHelp);
    s.footer.append(remove);
    s.cancel();
    s.save(t("Salvar vínculo"), async () => {
      await ui().rpc("saveAssistBinding", {client: client.value, project: project.value, provider: provider.value,
        session: session.value.trim(), prime: provider.value === "claude" && warm.input.checked});
      await s.done(undefined, t("Vínculo salvo."));
    });
    load();
    list.focus();
  }

  async function assist() {
    const data = ui().getMeeting();
    const meeting = data?.meeting;
    if (!meeting) return;
    const live = meeting.state === "gravando";
    const s = modal(t("Me ajuda a responder"), "assist");
    if (!s) return;
    const saved = assistSessions.get(meeting.id) || data.assistBinding || {};
    const provider = select([["codex", "Codex"], ["claude", "Claude Code"]]);
    provider.value = saved.provider || "codex";
    const session = el("input", "entry");
    session.type = "text";
    session.maxLength = 64;
    session.required = true;
    session.autocomplete = "off";
    session.value = saved.session || "";
    const warm = check(t("Pré-aquecer o contexto do Claude Code"), Boolean(saved.prime));
    const warmHelp = el("p", "help", t("Faz uma chamada à IA antes da pergunta, usando a sessão escolhida. A transcrição só é enviada quando você pede a sugestão."));
    const warmOption = el("section", "summary-option");
    warmOption.append(warm.wrap, warmHelp);
    warmOption.hidden = provider.value !== "claude";
    const question = el("input", "entry");
    question.maxLength = 500;
    question.value = saved.question || "";
    const until = el("input", "entry");
    until.type = "number";
    until.step = "any";
    until.required = true;
    until.min = .01;
    until.max = meeting.duration;
    const position = ui().position();
    if (position > 0) until.value = position.toFixed(2);
    const answer = el("p", "assist-answer");
    answer.hidden = true;
    const contextStatus = el("p", "help");
    contextStatus.setAttribute("role", "status");
    contextStatus.hidden = true;
    const floating = el("div", "row");
    s.add(el("p", "help", t("A IA recebe até 55 segundos de texto e usa a sessão escolhida. A sugestão aparece só aqui.")),
      field(t("Provedor de IA"), provider), field(t("ID da sessão existente"), session),
      el("p", "help", t("Use o ID de uma sessão local que já tenha o contexto da reunião.")), warmOption, contextStatus,
      field(t("Pergunta ou foco (opcional)"), question));
    if (!live) s.add(field(t("Ponto do replay (segundos)"), until));
    s.add(answer, floating);
    const close = button(t("Fechar"), "quiet", () => s.dialog.close());
    const cancel = button(t("Cancelar sugestão"), "quiet", async () => {
      try { await ui().rpc("cancelAssist", {id: meeting.id}); }
      catch (error) { s.message(error.message, true); }
    });
    cancel.hidden = true;
    s.footer.append(close, cancel);
    let timer, prepareTimer;
    let requested = false;
    const activate = button(t("Ativar transcrição ao vivo"), "primary", () => s.act(async () => {
      await ui().rpc("enableAssist", {id: meeting.id});
      await update();
    }));
    if (live) floating.append(activate);
    const generate = s.save(t("Gerar sugestão"), async () => {
      const selection = {provider: provider.value, session: session.value.trim(), question: question.value};
      assistSessions.set(meeting.id, {...selection, prime: warm.input.checked});
      await ui().rpc("startAssist", {id: meeting.id, ...selection, at: live ? null : Number(until.value)});
      requested = true;
      await update();
    });
    if (live) generate.hidden = true;
    const number = seconds => new Intl.NumberFormat(locale(), {maximumFractionDigits: 1}).format(seconds);
    function prepare() {
      clearTimeout(prepareTimer);
      const id = session.value.trim().toLowerCase();
      const selected = provider.value;
      const prime = selected === "claude" && warm.input.checked;
      warmOption.hidden = selected !== "claude";
      if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id)) {
        contextStatus.hidden = true;
        return;
      }
      contextStatus.hidden = false;
      contextStatus.textContent = t(selected === "claude" ? "Preparando o Claude Code…" : "Preparando o contexto do Codex…");
      assistSessions.set(meeting.id, {provider: selected, session: id, question: question.value, prime});
      prepareTimer = setTimeout(async () => {
        try {
          await ui().rpc("prepareAssist", {id: meeting.id, session: id, provider: selected, prime});
          await update();
        } catch(error) { if (s.dialog.open) s.message(error.message, true); }
      }, 250);
    }
    session.addEventListener("input", prepare);
    provider.addEventListener("change", prepare);
    warm.input.addEventListener("change", prepare);
    async function update() {
      if (!s.dialog.open) return;
      clearTimeout(timer);
      try {
        const status = await ui().rpc("assistStatus", {id: meeting.id});
        if (!s.dialog.open) return;
        const running = status.state === "running";
        const justFinished = requested && !running;
        requested = running;
        const context = status.assistPreparation || status.codexPreparation;
        const claude = provider.value === "claude";
        const selected = context?.provider || "codex";
        const preparation = selected === provider.value && context?.session === session.value.trim().toLowerCase()
          && Boolean(context.prime) === (claude && warm.input.checked) ? context.state : null;
        const contextMessages = claude ? {warming: "Preparando o Claude Code…", ready: "Claude Code pronto para a próxima pergunta.",
          error: "Não foi possível preparar o Claude Code. Você pode tentar ao gerar a sugestão."} :
          {warming: "Preparando o contexto do Codex…", ready: "Codex pronto para a próxima pergunta.",
            error: "Não foi possível preparar o Codex. Você pode tentar ao gerar a sugestão."};
        contextStatus.hidden = running || !preparation;
        if (preparation) contextStatus.textContent = t(contextMessages[preparation]);
        generate.hidden = running || live && (!status.liveReady || Boolean(status.liveError));
        activate.hidden = status.live;
        cancel.hidden = !running;
        if (status.text) { answer.textContent = status.text; answer.hidden = false; }
        else { answer.textContent = ""; answer.hidden = true; }
        if (running) {
          s.message(t(status.segments ? "Aguardando o provedor de IA…" : "Preparando o trecho da conversa…"));
        } else if (status.state === "done") {
          const message = t("Sugestão em {seconds} s.", {seconds: number(status.totalSeconds ?? 0)});
          s.message(message + (status.incomplete ? " " + t("A transcrição ao vivo pode estar incompleta.") : ""));
        } else if (status.liveError) s.message(systemMessage(status.liveError), true);
        else if (status.state === "error") s.message(systemMessage(status.message), true);
        else if (status.state === "cancelled") s.message(t("Sugestão cancelada."));
        else if (live && status.live && !status.liveReady) {
          s.message(t("Carregando o transcritor ao vivo…"));
        } else if (live && status.liveReady) s.message(t("Transcrição ao vivo ativa. Clique em Gerar sugestão depois da pergunta."));
        if (running || preparation === "warming" || live && status.live && !status.liveReady) {
          timer = setTimeout(update, running ? 160 : 350);
        } else if (justFinished && status.state === "done" && !preparation && (live || !claude)) prepare();
      } catch (error) { if (s.dialog.open) s.message(error.message, true); }
    }
    s.dialog.addEventListener("close", () => {
      clearTimeout(timer);
      clearTimeout(prepareTimer);
      if (requested) ui().rpc("cancelAssist", {id: meeting.id}).catch(() => {});
    }, {once:true});
    await update();
    if (saved.session && contextStatus.hidden) prepare();
  }

  window.VozesDialogs = {setup, review, name, group, models, mcp, assist};
})();
