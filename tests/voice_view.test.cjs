const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright-core");

let browser;
before(async () => { browser = await chromium.launch({channel: "chrome"}); });
after(async () => { await browser?.close(); });

const url = pathToFileURL(path.resolve(__dirname, "../app/web/index.html")).href;
const row = (seq, key, speaker, speaker_confirmed = false) => ({
  seq, key, speaker, speaker_confirmed, track: key.startsWith("mic-") ? "microfone" : "arquivo",
  start: seq, end: seq + 1, text: "Fala " + seq
});

async function openMeeting(t, rows) {
  const page = await browser.newPage({locale: "pt-BR"});
  t.after(() => page.close());
  await page.addInitScript(rows => {
    const meeting = {id: "demo", title: "Ensaio", lang: "pt", state: "pronta", duration: 10};
    const detail = {meeting, rows, samples: {}, tracks: [], notes: []};
    let receive;
    window.chrome ??= {};
    window.chrome.webview = {
      addEventListener(_, handler) { receive = handler; },
      postMessage({id, method, params}) {
        let result;
        if (method === "list") result = {meetings: [meeting], active: null, stage: null};
        if (method === "meeting") result = detail;
        if (method === "status") result = {active: null, stage: null};
        if (method === "assign") {
          const speech = rows.find(r => r.seq === params.seq);
          Object.assign(speech, {key: "manual-demo", speaker: params.name, speaker_confirmed: true});
        }
        queueMicrotask(() => receive({data: {id, result}}));
      }
    };
  }, rows);
  await page.goto(url);
  await page.getByRole("button", {name: "Vozes", exact: true}).click();
  return page;
}

test("three detected or named voices have three cards despite abstentions on both tracks", async t => {
  const page = await openMeeting(t, [
    row(1, "voz-0", "Pessoa 1"), row(2, "incerta", "Voz a conferir"),
    row(3, "incerta", "Voz a conferir"), row(4, "voz-1", "Pessoa 2"),
    row(5, "remoto", "Ana", true), row(6, "mic-incerta", "Microfone a conferir")
  ]);
  assert.match(await page.locator(".meta").innerText(), /\b3 vozes\b/);
  assert.deepEqual(await page.locator(".voice-head strong").allTextContents(), ["Pessoa 1", "Pessoa 2", "Ana"]);
  await page.locator("summary").filter({hasText: "3 falas sem voz identificada"}).click();
  await page.getByRole("button", {name: /Fala 3/}).click();
  const third = page.locator('[data-seq="3"]');
  assert.equal(await third.evaluate(el => document.activeElement === el), true);
  await third.click();
  assert.equal(await page.locator("dialog[open] textarea").inputValue(), "Fala 3");
});

test("desktop language follows Windows, changes from Settings and survives reload", async t => {
  const page = await browser.newPage({locale: "fr-FR"});
  t.after(() => page.close());
  await page.addInitScript(() => {
    const meeting = {id: "demo", title: "Configurações", lang: "pt", state: "pronta", duration: 10};
    const rows = [
      {seq: 1, key: "voz-0", speaker: "Pessoa 1", track: "arquivo", start: 0, end: 1, text: "Nova gravação"},
      {seq: 2, key: "voz-1", speaker: "Pessoa 2", speaker_confirmed: true, track: "arquivo", start: 1, end: 2, text: "Olá"}
    ];
    const settings = {ready: true, models: [], download: 0, free: 1e10, installedBytes: 0};
    let reply;
    window.chrome ??= {};
    window.chrome.webview = {
      addEventListener(_, handler) { reply = handler; },
      postMessage({id, method}) {
        const result = {list: {meetings: [meeting]}, meeting: {meeting, rows, tracks: [], notes: [], summary: {state: "ready", rows}},
          models: settings, systemLocale: "en-US"}[method];
        queueMicrotask(() => reply({data: {id, result}}));
      }
    };
  });
  await page.goto(url);
  await page.getByRole("button", {name: "Settings", exact: true}).click({timeout: 4000});
  await page.getByLabel("Interface language").selectOption("es");
  await page.getByRole("heading", {name: "Configuración", exact: true}).waitFor();
  await page.getByRole("dialog").getByRole("button", {name: "Cerrar", exact: true}).last().click();
  await page.getByRole("button", {name: "Transcripción", exact: true}).waitFor();
  assert.equal(await page.locator("html").getAttribute("lang"), "es");
  assert.equal(await page.locator("#heading h1").innerText(), "Configurações");
  assert.deepEqual(await page.locator(".fragment").allTextContents(), ["Nova gravação", "Olá"]);
  await page.getByRole("button", {name: "Resumen", exact: true}).click();
  assert.deepEqual(await page.locator(".summary-quote").allTextContents(), ["Nova gravação", "Olá"]);
  assert.deepEqual(await page.locator(".note-head strong").allTextContents(), ["Persona 1", "Pessoa 2"]);
  await page.reload();
  await page.getByRole("button", {name: "Configuración", exact: true}).click();
  await page.getByLabel("Idioma de la interfaz").selectOption("pt-BR");
  await page.getByRole("heading", {name: "Configurações", exact: true}).last().waitFor();
  assert.equal(await page.locator("html").getAttribute("lang"), "pt-BR");
});

test("first launch localizes model setup and a language change preserves the Liquid selection", async t => {
  const page = await browser.newPage({locale: "es-MX", viewport: {width: 740, height: 490}});
  t.after(() => page.close());
  await page.addInitScript(() => {
    let reply;
    const settings = {ready: false, download: 2267116533, free: 1e10, installedBytes: 2267116533,
      models: [{name: "Whisper", purpose: "Transcrição em vários idiomas", config: "GPU", bytes: 1e9}],
      summary: {available: true, bytes: 780577271, download: 756506481}};
    window.chrome ??= {};
    window.chrome.webview = {
      addEventListener(_, handler) { reply = handler; },
      postMessage({id, method}) {
        const result = {list: {meetings: []}, models: settings}[method];
        queueMicrotask(() => reply({data: {id, result}}));
      }
    };
  });
  await page.goto(url);
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("heading", {name: "Preparar OutVoice", exact: true}).waitFor();
  assert.match(await dialog.innerText(), /2,27 GB|2\.27 GB/);
  assert.match(await dialog.innerText(), /Transcripción en varios idiomas/);
  const liquid = dialog.getByRole("checkbox", {name: "Activar resúmenes locales con Liquid"});
  assert.equal(await liquid.isChecked(), false);
  await liquid.check();
  await dialog.getByLabel("Idioma de la interfaz").selectOption("en");
  await dialog.getByRole("heading", {name: "Set up OutVoice", exact: true}).waitFor();
  assert.equal(await dialog.getByRole("checkbox", {name: "Enable local summaries with Liquid"}).isChecked(), true);
  await dialog.getByRole("button", {name: "Install selected models", exact: true}).waitFor();
});

test("unknown-only meeting gains its first voice when one utterance is assigned", async t => {
  const page = await openMeeting(t, [
    row(1, "incerta", "Voz a conferir"), row(2, "mic-incerta", "Microfone a conferir")
  ]);
  assert.match(await page.locator(".meta").innerText(), /\b0 vozes\b/);
  assert.deepEqual(await page.locator(".voice-head strong").allTextContents(), []);
  await page.getByRole("button", {name: "Transcrição", exact: true}).click();
  await page.locator(".turn").filter({hasText: "Fala 2"})
    .getByRole("button", {name: "Corrigir voz deste trecho"}).click();
  const dialog = page.getByRole("dialog");
  const name = dialog.getByRole("textbox");
  assert.equal(await name.inputValue(), "");
  await name.fill("Bia");
  await dialog.getByRole("button", {name: "Atribuir falante"}).click();
  await page.locator(".turn").filter({hasText: "Bia"}).waitFor();
  assert.match(await page.locator(".turn").filter({hasText: "Fala 1"}).innerText(), /Voz a conferir/);
  await page.getByRole("button", {name: "Vozes", exact: true}).click();
  assert.match(await page.locator(".meta").innerText(), /\b1 voz\b/);
  assert.deepEqual(await page.locator(".voice-head strong").allTextContents(), ["Bia"]);
});

test("reply assistance sends one explicit replay request with the chosen provider and position", async t => {
  const page = await browser.newPage({locale: "pt-BR"});
  t.after(() => page.close());
  await page.addInitScript(() => {
    const meeting = {id: "demo", title: "Piloto", lang: "pt", state: "pronta", duration: 30};
    let reply;
    window.requests = [];
    window.preparations = [];
    window.chrome ??= {};
    window.chrome.webview = {
      addEventListener(_, handler) { reply = handler; },
      postMessage({id, method, params}) {
        if (method === "startAssist") window.requests.push(params);
        if (method === "prepareAssist") window.preparations.push(params);
        const suggestion = window.requests.length ? {state: "done", text: "Sugestão de teste", totalSeconds: 2.3} : {};
        if (window.preparations.length) suggestion.assistPreparation = {state: "ready", ...window.preparations.at(-1)};
        const result = {list: {meetings: [meeting]}, meeting: {meeting, rows: [], tracks: [], notes: []},
          assistStatus: suggestion, startAssist: suggestion}[method];
        queueMicrotask(() => reply({data: {id, result}}));
      }
    };
  });
  await page.goto(url);
  await page.getByRole("button", {name: "Me ajuda a responder"}).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("ID da sessão existente").fill("12345678-1234-1234-1234-123456789abc");
  await dialog.getByText("Codex pronto para a próxima pergunta.", {exact:true}).waitFor();
  assert.deepEqual(await page.evaluate(() => window.preparations), [{id: "demo", session: "12345678-1234-1234-1234-123456789abc",
    provider:"codex", prime:false}]);
  await dialog.getByLabel("Provedor de IA").selectOption("claude");
  await dialog.getByRole("checkbox", {name: "Pré-aquecer o contexto do Claude Code"}).check();
  await dialog.getByText("Claude Code pronto para a próxima pergunta.", {exact:true}).waitFor();
  assert.deepEqual(await page.evaluate(() => window.preparations.at(-1)), {id: "demo",
    session: "12345678-1234-1234-1234-123456789abc", provider:"claude", prime:true});
  await dialog.getByLabel("Ponto do replay (segundos)").fill("12.5");
  assert.deepEqual(await page.evaluate(() => window.requests), []);
  await dialog.getByRole("button", {name: "Gerar sugestão"}).click();
  await dialog.getByText("Sugestão de teste", {exact: true}).waitFor();
  assert.deepEqual(await page.evaluate(() => window.requests), [{id: "demo", provider: "claude",
    session: "12345678-1234-1234-1234-123456789abc", question: "", at: 12.5}]);
});

test("a saved project link is picked by the briefing and shown when recording starts", async t => {
  const page = await browser.newPage({locale: "pt-BR"});
  t.after(() => page.close());
  await page.addInitScript(() => {
    let reply, saved, recording;
    const meeting = {id: "demo", title: "Mara7el", lang: "en", state: "gravando"};
    const models = {ready: true, coreReady: true, models: [], download: 0, free: 1e10, installedBytes: 0};
    window.chrome ??= {};
    window.chrome.webview = {
      addEventListener(_, handler) { reply = handler; },
      postMessage({id, method, params}) {
        if (method === "saveAssistBinding") saved = {id: "saved-link", ...params};
        if (method === "start") {recording = true; window.recordingParams = params;}
        const state = recording ? {active: meeting.id, stage: "gravando"} : {active: null, stage: null};
        const result = {models, assistBindings: saved ? [saved] : [], saveAssistBinding: saved,
          list: {...state, meetings: recording ? [meeting] : []},
          setup: {plan: {id:"plan-eye", title:"Mara7el", lang:"en", client:"Mara7el", project:"Eye", assistBinding:saved},
            assistBindings: saved ? [saved] : [], mics:[{index:2,name:"Mic"}], outputs:[{index:3,name:"Audio"}]},
          start: {id:meeting.id}, meeting: {meeting, rows:[], tracks:[], notes:[], assistBinding:saved},
          status: {...state, boundAssist: recording ? {state:"ready", provider:"claude"} : null},
          assistStatus: {live:true, liveReady:true}}[method];
        queueMicrotask(() => reply({data: {id, result}}));
      }
    };
  });
  await page.goto(url);
  await page.getByRole("button", {name:"Configurações", exact:true}).click();
  await page.getByRole("button", {name:"Vínculos de assistência", exact:true}).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Cliente do vínculo").fill("Mara7el");
  await dialog.getByLabel("Projeto do vínculo (opcional)").fill("Eye");
  await dialog.getByLabel("Provedor de IA").selectOption("claude");
  await dialog.getByLabel("ID da sessão existente").fill("12345678-1234-1234-1234-123456789abc");
  await dialog.getByRole("button", {name:"Salvar vínculo"}).click();
  await page.locator("#new").click();
  await dialog.getByText("O OutVoice vai preparar Mara7el · Eye · Claude Code ao começar.").waitFor();
  await dialog.getByRole("button", {name:"Iniciar gravação"}).click();
  await page.getByText("Claude Code pronto para responder.").waitFor();
  assert.equal(await page.evaluate(() => window.recordingParams.planId), "plan-eye");
  assert.equal(await page.evaluate(() => window.recordingParams.assistBindingId), null);
  await page.getByRole("button", {name:"Me ajuda a responder"}).click();
  assert.equal(await dialog.getByLabel("Provedor de IA").inputValue(), "claude");
  assert.equal(await dialog.getByLabel("ID da sessão existente").inputValue(), "12345678-1234-1234-1234-123456789abc");
});
