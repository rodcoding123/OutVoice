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
  const page = await browser.newPage();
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
