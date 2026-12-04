"use strict";
window.OutVoiceI18n = (() => {
  const locales = {"pt-BR": "Português (Brasil)", en: "English", es: "Español"};
  const savedKey = "voz.locale";
  const normalize = value => ({pt: "pt-BR", en: "en", es: "es"})[String(value || "").toLowerCase().split(/[-_]/)[0]];
  const storage = () => { try { return localStorage.getItem(savedKey); } catch { return null; } };
  let systemLocale = normalize(navigator.language) || "pt-BR";
  let preference = normalize(storage()) || "auto";
  const locale = () => preference === "auto" ? systemLocale : preference;
  let bindings;

  function t(message, values = {}) {
    if (typeof message !== "string") return message;
    const translations = Object.hasOwn(outvoiceMessages, message) ? outvoiceMessages[message] : null;
    const index = locale() === "en" ? 0 : locale() === "es" ? 1 : -1;
    return (translations?.[index] || message).replace(/\{(\w+)\}/g, (token, key) =>
      Object.hasOwn(values, key) ? String(values[key]) : token);
  }

  function apply() {
    document.documentElement.lang = locale();
    bindings ??= [...document.querySelectorAll("[data-i18n]")].flatMap(node =>
      node.dataset.i18n.split(" ").map(attr => [node, attr, node.getAttribute(attr) ?? node.textContent]));
    for (const [node, attr, message] of bindings) {
      if (attr === "text") node.textContent = t(message);
      else node.setAttribute(attr, t(message));
    }
  }

  function setSystem(value) {
    if (value) systemLocale = normalize(value) || "pt-BR";
    apply();
  }

  function setPreference(value) {
    preference = normalize(value) || "auto";
    try { localStorage.setItem(savedKey, preference); } catch {}
    apply();
  }

  function count(singular, plural, value) {
    return t(value === 1 ? singular : plural, {count: new Intl.NumberFormat(locale()).format(value)});
  }

  function speakerLabel(row, fallback = "Voz sem nome") {
    const name = row.speaker;
    if (!name) return t(fallback);
    if (row.speaker_confirmed || row.key?.startsWith("manual-")) return name;
    const numbered = /^(Pessoa|Microfone) (\d+)$/.exec(name);
    if (numbered && /^(?:mic-)?voz-/.test(row.key)) return t(`${numbered[1]} {number}`, {number: numbered[2]});
    const generated = {microfone: "Meu microfone", incerta: "Voz a conferir", "mic-incerta": "Microfone a conferir", remoto: "Chamada"};
    return generated[row.key] === name ? t(name) : name;
  }

  function systemMessage(message) {
    if (typeof message !== "string" || locale() === "pt-BR") return message;
    if (Object.hasOwn(outvoiceMessages, message)) return t(message);
    let match = /^Baixando (.+)$/.exec(message);
    if (match) return t("Baixando {file}", {file: match[1]});
    match = /^Separando vozes · (\d+)%$/.exec(message);
    if (match) return t("Separando vozes · {percent}%", {percent: match[1]});
    match = /^Lendo faixa · (.+)$/.exec(message);
    const track = key => t(({microfone: "Microfone", chamada: "Chamada", arquivo: "Arquivo"})[key] || key);
    if (match) return t("Lendo faixa · {track}", {track: track(match[1])});
    match = /^(Conferindo leituras|Conferindo palavras no contexto acústico) · (.+) · (\d+)\/(\d+)$/.exec(message);
    if (match) return t(`${match[1]} · {track} · {current}/{total}`, {track: track(match[2]), current: match[3], total: match[4]});
    match = /^(Transcrevendo|Conferindo vocabulário) · (.+) · (\d+)%$/.exec(message);
    if (match) return t(`${match[1]} · {track} · {percent}%`, {track: track(match[2]), percent: match[3]});
    return message.split(/(?<=\.)\s+/).map(part => {
      const reason = /^As leituras (em contexto )?divergem sobre (.+)\.$/.exec(part);
      if (reason) return t(reason[1] ? "As leituras em contexto divergem sobre {reason}." : "As leituras divergem sobre {reason}.",
        {reason: reason[2].split(", ").map(v => t(v)).join(", ")});
      return part.split(/( · |, )/).map(v => t(v)).join("");
    }).join(" ");
  }

  return {t, count, locale, locales, preference: () => preference, setSystem, setPreference, speakerLabel, systemMessage};
})();
