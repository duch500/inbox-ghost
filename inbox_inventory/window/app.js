"use strict";
// Okno programu. Teksty z maili są niezaufane: wstawiamy je tylko jako textContent.

const csrf = document.querySelector("meta[name=csrf]").content;
const byId = (id) => document.getElementById(id);
const PAGE = 200;
const MAX_PAGE = 500000;
const DECISIONS = ["delete", "limit", "keep", "junk"];
const GOOGLE = "https://console.cloud.google.com";
const WIZARD_LINKS = {
  2: `${GOOGLE}/projectcreate`,
  3: `${GOOGLE}/apis/library/gmail.googleapis.com`,
  4: `${GOOGLE}/auth/branding`,
  5: `${GOOGLE}/auth/audience`,
  6: `${GOOGLE}/auth/scopes`,
  7: `${GOOGLE}/auth/clients`,
};
const SPONSOR = "https://github.com/sponsors/duch500";
const MAX_MBOX = 200 * 1024 ** 3;
const SCOPE = "https://www.googleapis.com/auth/gmail.compose";

let texts = {};
let state = null;
let gmail = { connected: false, client: false };
let job = { running: false, log: [] };
let step = 1;
let shown = PAGE;
let current = "";
let group = "batch";
let off = false;
let unsaved = 0;
let saving = Promise.resolve();
let haveFile = false;
const selected = new Set();
const history = [];
const filters = { search: "", status: "", decision: "", sort: "status" };

// Pomocnicze

function language() {
  return state?.settings.language || (navigator.language.startsWith("pl") ? "pl" : "en");
}

function t(key, params = {}) {
  let result = texts[key]?.[language()] ?? key;
  for (const [name, value] of Object.entries(params)) result = result.replaceAll(`{${name}}`, value);
  return result;
}

function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(options)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (["value", "checked", "disabled", "hidden", "selected"].includes(name)) node[name] = value;
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

function button(label, action, options = {}) {
  return el("button", { type: "button", onclick: action, ...options }, label);
}

function link(label, href, options = {}) {
  // Tylko zwykłe strony, nigdy javascript: ani data:.
  if (!/^(https?:\/\/|mailto:)/.test(href)) return null;
  return el("a", { href, target: "_blank", rel: "noopener noreferrer", ...options }, label);
}

function field(label, input) {
  return el("label", { class: "field" }, label, input);
}

function select(options, value, action, extra = {}) {
  return el("select", { onchange: (event) => action(event.target.value), ...extra },
    options.map(([key, label]) => el("option", { value: key, selected: key === value }, label)));
}

let messageTimer = 0;
function say(text) {
  byId("message").textContent = text;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { byId("message").textContent = ""; }, 7000);
}

function errorText(error) {
  return t(error.code, translated(error.params || {}));
}

function translated(params) {
  return params.reason && texts[`obstacle.${params.reason}`]
    ? { ...params, reason: t(`obstacle.${params.reason}`) } : params;
}

async function request(path, body, type) {
  let response;
  try {
    response = await fetch(path, { method: "POST", body, headers: { "Content-Type": type, "X-CSRF": csrf } });
  } catch {
    // Program przerywa czytanie złego pliku, a przeglądarka widzi to jako zerwane połączenie.
    if (path === "/import") {
      const now = await api("job");
      if (now.name === "import" && now.error) throw now.error;
    }
    turnOff("app.off");
    throw { code: "app.off" };
  }
  if (response.status === 403) {
    turnOff("app.off");
    throw { code: "app.off" };
  }
  const data = await response.json().catch(() => ({ code: "error.unexpected", params: { reason: response.status } }));
  if (!response.ok) throw data;
  return data;
}

const api = (name, data = {}) => request(`/api/${name}`, JSON.stringify(data), "application/json");

function turnOff(key) {
  if (off) return;
  off = true;
  byId("dialog").close();
  byId("steps").replaceChildren();
  byId("tools").replaceChildren();
  byId("main").replaceChildren(el("div", { class: "card" }, t(key)));
}

// Wykonuje działanie, odświeża stan i pokazuje błąd zwykłym zdaniem.
async function act(name, data, done) {
  try {
    const result = await api(name, data);
    await refresh();
    if (done) say(typeof done === "function" ? done(result) : done);
    return result;
  } catch (error) {
    if (off) return null;
    await refresh();
    say(errorText(error));
    return null;
  }
}

async function refresh() {
  if (off) return;
  const fresh = await api("state");
  // Odpowiedź sprzed niezapisanych decyzji cofnęłaby je na ekranie.
  if (unsaved > 0) return;
  state = fresh;
  render();
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    say(t("ui.copied"));
  } catch {
    say(t("ui.copy_failed"));
  }
}

// Okna dialogowe

function openDialog(title, ...content) {
  const dialog = byId("dialog");
  dialog.replaceChildren(el("h2", { id: "dialog-title" }, title), ...content.flat(Infinity).filter(Boolean));
  if (!dialog.open) dialog.showModal();
}

const closeDialog = () => byId("dialog").close();

// Zwraca liczbę całkowitą z pola albo null i pokazuje, co poprawić.
function wholeNumber(input, min, max) {
  const value = input.value.trim();
  const number = Number(value);
  if (/^\d{1,6}$/.test(value) && number >= min && number <= max) return number;
  say(t("error.bad_number", { min, max }));
  input.focus();
  return null;
}

function buttons(...items) {
  return el("div", { class: "row end" }, button(t("ui.cancel"), closeDialog), items);
}

function confirmDialog(title, text, label, action, danger = false) {
  openDialog(title, el("p", {}, text),
    buttons(button(label, () => { closeDialog(); action(); }, { class: danger ? "danger" : "main" })));
}

// Rysowanie

function render() {
  if (off || !state) return;
  document.documentElement.lang = language();
  document.documentElement.dataset.theme = state.settings.theme;
  const key = document.activeElement?.dataset?.key;
  const position = document.activeElement?.selectionStart;
  renderHeader();
  const views = { 1: viewLoad, 2: viewDecide, 3: viewCheck, 4: viewSend };
  const content = welcoming() ? viewWelcome() : [jobCard(), views[step]()];
  byId("main").replaceChildren(...[content].flat(Infinity).filter(Boolean));
  if (key) {
    const node = document.querySelector(`[data-key="${CSS.escape(key)}"]`);
    node?.focus({ preventScroll: true });
    if (node && typeof position === "number" && node.setSelectionRange) node.setSelectionRange(position, position);
  }
}

function renderHeader() {
  byId("demo").hidden = !state.demo;
  byId("demo").textContent = t("app.demo");
  if (welcoming()) {
    // Na powitaniu wszystkie wybory są na środku ekranu.
    byId("steps").replaceChildren();
    byId("tools").replaceChildren();
    return;
  }
  byId("steps").replaceChildren(...[1, 2, 3, 4].map((number) =>
    button(t(`step.${number}`), () => go(number), {
      "aria-current": number === step ? "step" : null, "data-key": `step${number}`,
      disabled: number > 1 && !state.companies.length,
    })));
  const other = language() === "pl" ? "en" : "pl";
  byId("tools").replaceChildren(
    button(other.toUpperCase(), () => act("settings", { language: other }),
      { "data-key": "language", lang: other, "aria-label": other === "en" ? "English" : "Polski" }),
    button("◐", toggleTheme, { "data-key": "theme", "aria-label": t("ui.theme"), title: t("ui.theme") }),
    button(t("ui.settings"), openSettings, { "data-key": "settings" }));
}

function toggleTheme() {
  const dark = state.settings.theme
    ? state.settings.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  act("settings", { theme: dark ? "light" : "dark" });
}

function go(number) {
  step = number;
  shown = PAGE;
  render();
  byId("main").focus({ preventScroll: true });
  scrollTo(0, 0);
}

function heading(title, lead) {
  return [el("h2", {}, t(title)), lead && el("p", { class: "lead" }, t(lead))];
}

function more(total) {
  if (total <= shown) return null;
  return el("div", { class: "row" },
    button(t("ui.more", { count: Math.min(PAGE, total - shown) }), () => { shown += PAGE; render(); }, { "data-key": "more" }),
    button(t("ui.show_all", { count: total }), () => { shown = total; render(); }, { "data-key": "show-all" }));
}

// Powitanie i podpowiedzi

const welcoming = () => state.settings.welcome !== "1";

function choice(name, options) {
  const value = name === "language" ? language() : state.settings[name];
  return el("div", { class: "row", role: "group", "aria-label": t(`welcome.${name}`) },
    options.map(([key, label]) => button(label, () => act("settings", { [name]: key }),
      { class: "big", lang: name === "language" ? key : null, "aria-pressed": String(key === value),
        "data-key": `welcome-${name}-${key}` })));
}

function viewWelcome() {
  return el("section", { class: "card welcome" }, el("h2", {}, t("welcome.title")),
    el("p", {}, t("welcome.choose")),
    choice("language", [["pl", "Polski"], ["en", "English"]]),
    choice("theme", [["light", t("welcome.light")], ["dark", t("welcome.dark")], ["", t("welcome.system")]]),
    ["what", "privacy", "control"].map((key) => el("p", { class: "lead" }, t(`welcome.${key}`))),
    el("h3", {}, t("welcome.steps")),
    el("ol", {}, [1, 2, 3, 4].map((number) => el("li", {}, t(`welcome.step${number}`)))),
    el("h3", {}, t("welcome.need")),
    el("ul", {}, [1, 2, 3].map((number) => el("li", {}, t(`welcome.need${number}`)))),
    button(t("welcome.start"), startWork, { class: "main big", "data-key": "welcome-start" }));
}

async function startWork() {
  if (await act("settings", { welcome: "1" })) go(step);
}

// Pokazuje element i ustawia na nim fokus, żeby było widać, gdzie działać.
function point(key) {
  const node = document.querySelector(`[data-key="${key}"]`);
  node?.scrollIntoView({ block: "center" });
  node?.focus({ preventScroll: true });
}

// Ramka „Co teraz zrobić”. Czynność: { text, done, actions }, gdzie done to
// true, false albo null, gdy program nie może tego sprawdzić. Bieżąca jest
// pierwsza niezrobiona i tylko ona ma przyciski.
function guide(items, nextStep) {
  if (state.settings.guide === "off") {
    return el("p", { id: "guide" }, button(t("guide.show"), () => act("settings", { guide: "" }), { "data-key": "guide-toggle" }));
  }
  const now = items.find((item) => item.done === false);
  return el("section", { id: "guide", class: "card guide", "aria-labelledby": "guide-title" },
    el("div", { class: "row spread" }, el("h3", { id: "guide-title" }, t("guide.title")),
      button(t("guide.hide"), () => act("settings", { guide: "off" }), { "data-key": "guide-toggle" })),
    el("ol", {}, items.map((item) => el("li", { class: item === now ? "now" : item.done ? "done" : null,
      "aria-current": item === now ? "step" : null },
      item.done && el("span", { class: "tag good" }, `✓ ${t("guide.done")}`), item.done && " ",
      item === now && el("span", { class: "tag" }, t("guide.now")), item === now && " ",
      el("span", {}, item.text),
      item === now && item.actions && el("div", { class: "row" }, item.actions)))),
    !now && el("p", { class: "row" }, t("guide.all_done"),
      nextStep && button(t("guide.next", { step: nextStep }), () => go(nextStep), { class: "main", "data-key": "guide-main" })));
}

const guideButton = (label, action, options = {}) =>
  button(t(label), action, { class: "main", "data-key": "guide-main", ...options });

// Główny przycisk jest jeden: „Dalej” wyróżniamy dopiero, gdy nie ma podpowiedzi.
const nextClass = () => (state.settings.guide === "off" ? "main" : null);

function guideLoad() {
  const loaded = state.companies.length > 0;
  const chosen = step === 1 && document.querySelector("[data-key=file]")?.files.length > 0;
  return guide([
    { text: t("guide.load.email"), done: Boolean(state.settings.email),
      actions: guideButton("guide.load.email_button", () => point("email")) },
    { text: t("guide.load.export"), done: loaded || haveFile, actions: [
      link(t("guide.load.export_button"), "https://takeout.google.com/", { class: "button main", "data-key": "guide-main" }),
      button(t("guide.load.have"), () => { haveFile = true; updateLoadGuide(); point("guide-main"); }, { "data-key": "guide-have" })] },
    { text: t("guide.load.unpack"), done: loaded || null },
    { text: t("guide.load.file"), done: loaded, actions: chosen
      ? guideButton("load.start", () => document.querySelector("[data-key=load]").click())
      : guideButton("guide.load.file_button", () => document.querySelector("[data-key=file]").click()) },
  ], 2);
}

// Odświeża samą ramkę. Pełne rysowanie skasowałoby wybrany już plik.
function updateLoadGuide() {
  byId("guide")?.replaceWith(guideLoad());
}

function guideDecide() {
  const open = state.companies.filter((item) => !item.decision);
  const warned = open.filter((item) => item.warnings.length);
  const show = (status, decision) => () => {
    Object.assign(filters, { search: "", status, decision });
    shown = PAGE;
    current = "";
    render();
    document.querySelector(".item.current")?.scrollIntoView({ block: "center" });
  };
  return guide([
    { text: t("guide.decide.junk", { count: warned.length }), done: warned.length === 0,
      actions: guideButton("guide.decide.junk_button", show("warned", "none")) },
    { text: t("guide.decide.keep"), done: !open.length || state.companies.some((item) => item.decision === "keep"),
      actions: guideButton("guide.decide.keep_button", show("active", "none")) },
    { text: t("guide.decide.rest", { count: open.length }), done: open.length === 0,
      actions: [guideButton("guide.decide.rest_button", show("", "none")),
        state.companies.some((item) => groupOf(item)) && button(t("guide.next", { step: 3 }), () => go(3), { "data-key": "guide-skip" })] },
  ], 3);
}

function guideCheck(groups, missing) {
  const any = GROUPS.some((name) => groups[name].length);
  if (!any && !state.companies.some((item) => item.letter)) {
    return guide([{ text: t("guide.check.none"), done: false,
      actions: button(t("guide.next", { step: 2 }), () => go(2), { class: "main", "data-key": "guide-main" }) }]);
  }
  const show = (name) => () => { group = name; shown = PAGE; render(); document.querySelector(".list")?.scrollIntoView({ block: "center" }); };
  const skip = button(t("guide.next", { step: 4 }), () => go(4), { "data-key": "guide-skip" });
  return guide([
    { text: t("guide.check.identity"), done: !missing,
      actions: guideButton("guide.check.identity_button", () => point(state.settings.email ? "id-name" : "id-email")) },
    { text: t("guide.check.batch", { count: groups.batch.length }), done: !groups.batch.length,
      actions: guideButton("guide.check.batch_button", () => approveAll(groups.batch)) },
    { text: t("guide.check.single", { count: groups.single.length }), done: !groups.single.length,
      actions: [guideButton("guide.check.single_button", show("single")), skip] },
    { text: t("guide.check.address", { count: groups.address.length }), done: !groups.address.length,
      actions: [guideButton("guide.check.address_button", show("address")), skip] },
  ], 4);
}

function guideSend(ready, waiting) {
  const mode = state.settings.mode;
  const written = state.companies.some((item) => item.letter);
  const setMode = (name) => () => act("settings", { mode: name });
  const items = [];
  if (!ready.length && !waiting.length && !written) {
    items.push({ text: t("guide.send.nothing"), done: false, actions: button(t("guide.next", { step: 3 }), () => go(3), { class: "main", "data-key": "guide-main" }) });
  }
  items.push({ text: t("guide.send.mode"), done: Boolean(mode), actions: [guideButton("send.mode_simple", setMode("simple")),
    button(t("send.mode_gmail"), setMode("gmail"), { "data-key": "guide-gmail" })] });
  if (mode === "gmail") items.push(...guideGmail(ready, written));
  if (mode === "simple") {
    const first = ready.find((item) => !item.letter);
    items.push({ text: t("guide.send.manual", { count: ready.filter((item) => !item.letter).length }), done: written && !first && !waiting.length,
      actions: first && guideButton("guide.send.manual_button", () => point(`gmail-first-${first.domain}`)) });
  }
  if (waiting.length) {
    // Najpierw rozstrzygnięcie otwartych pism, dopiero potem następne.
    items.splice(-1, 0, { text: t("guide.send.confirm", { count: waiting.length }), done: false,
      actions: guideButton("guide.send.confirm_button", () => point(`sent-${waiting[0].domain}`)) });
  }
  items.push({ text: t("guide.send.track"), done: null });
  return guide(items);
}

function guideGmail(ready, written) {
  const busy = { disabled: job.running };
  return [
    { text: t("guide.send.connect"), done: gmail.connected, actions: guideButton("send.connect_button", () => openWizard(1), busy) },
    { text: t("guide.send.test"), done: Boolean(state.test_sent), actions: guideButton("send.test_button", () => runJob("test_letter"),
      { disabled: job.running || !state.settings.full_name }) },
    { text: t("guide.send.trial"), done: state.trials > 0, actions: guideButton("send.trial_button", () => runJob("trial"),
      { disabled: job.running || !ready.length }) },
    { text: t("guide.send.unlock"), done: state.unlocked, actions: guideButton("send.unlock_button", () => point("word"), busy) },
    { text: t("guide.send.go", { count: ready.length }), done: written && !ready.length, actions: guideButton("guide.send.go_button", () => point("limit"), busy) },
  ];
}

// Zadanie w tle

function jobCard() {
  if (!job.name || job.name === "import" || (!job.running && !job.log.length && !job.error)) return null;
  const bar = job.total ? el("progress", { max: job.total, "aria-label": t(`job.${job.name}`) }) : null;
  if (bar) bar.value = job.done;
  return el("section", { class: "card" },
    el("div", { class: "row" }, el("h3", {}, t(`job.${job.name}`)),
      job.running
        ? button(t("ui.stop"), () => { api("stop"); say(t("ui.stopping")); }, { "data-key": "stop" })
        : button(t("ui.close"), () => { job = { running: false, log: [] }; render(); }, { "data-key": "job-close" })),
    job.running && bar,
    job.log.length > 0 && el("ol", { class: "log", tabindex: "0", "aria-label": t(`job.${job.name}`) },
      job.log.map((entry) => el("li", {}, t(entry.code, translated(entry.params))))),
    job.error && el("p", { role: "alert" }, errorText(job.error)));
}

let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  let lines = -1;
  try {
    do {
      job = await api("job");
      if (job.log.length !== lines) {
        lines = job.log.length;
        await refresh();
      } else {
        render();
      }
      if (job.running) await new Promise((resolve) => setTimeout(resolve, 700));
    } while (job.running && !off);
    if (job.name === "login") gmail = await api("gmail_status");
    await refresh();
  } catch (error) {
    if (!off) say(errorText(error));
  } finally {
    polling = false;
  }
}

async function runJob(name, data) {
  if (await act(name, data)) poll();
}

// Krok 1

function viewLoad() {
  const email = el("input", { type: "email", autocomplete: "email", value: state.settings.email, "data-key": "email",
    onchange: () => saveEmail(email.value) });
  const file = el("input", { type: "file", accept: ".mbox,.mbx", "data-key": "file",
    onchange: () => { haveFile = true; updateLoadGuide(); } });
  const bar = el("progress", { max: 100, hidden: true, "aria-label": t("job.import") });
  const note = el("p", { role: "status" });
  const start = button(t("load.start"), () => loadFile(email.value, file.files[0], start, bar, note),
    { class: nextClass(), "data-key": "load" });
  const count = state.companies.length;
  return [
    heading("load.title", "load.lead"),
    guideLoad(),
    el("section", { class: "card" },
      field(t("load.email"), email), el("p", { class: "muted" }, t("load.email_why")),
      field(t("load.file"), file), start, bar, note,
      count > 0 && el("p", { class: "row" }, t("load.have", { count }),
        button(t("ui.next"), () => go(2), { "data-key": "next" }))),
    el("details", { class: "card", open: count ? null : "" }, el("summary", {}, t("load.how")),
      el("ol", {}, [1, 2, 3, 4].map((number) => el("li", {}, t(`load.how${number}`)))),
      link("takeout.google.com", "https://takeout.google.com/")),
  ];
}

async function saveEmail(email) {
  if (!email) return;
  try {
    await api("settings", { email });
    state.settings.email = email.trim();
    updateLoadGuide();
  } catch (error) {
    if (!off) say(errorText(error));
  }
}

// Zatrzymuje zły plik od razu, bez wysyłania go do programu. Program sprawdza go jeszcze raz.
async function fileProblem(file) {
  if (file.size > MAX_MBOX) return "error.file_too_big";
  const start = new Uint8Array(await file.slice(0, 65536).arrayBuffer());
  const signature = String.fromCharCode(...start.slice(0, 4));
  if (/\.(zip|tgz|gz|7z|rar)$/i.test(file.name) || /^(PK|\x1f\x8b|7z\xbc\xaf|Rar!)/.test(signature)) return "error.archive_file";
  return !start.length || start.includes(0) ? "error.not_mbox" : null;
}

async function loadFile(email, file, start, bar, note) {
  if (email) {
    try {
      await api("settings", { email });
    } catch (error) {
      return say(errorText(error));
    }
  }
  if (!file) return say(t("load.choose"));
  const problem = await fileProblem(file);
  if (problem) {
    note.textContent = t(problem);
    return;
  }
  start.disabled = true;
  bar.hidden = false;
  const timer = setInterval(async () => {
    const now = await api("job").catch(() => null);
    if (!now?.total) return;
    const percent = Math.floor((100 * now.done) / now.total);
    bar.value = percent;
    note.textContent = t("load.working", { percent });
  }, 500);
  try {
    const result = await request("/import", file, "application/octet-stream");
    clearInterval(timer);
    if (result.error) throw result.error;
    await refresh();
    go(2);
    say(t("load.done", result.result));
  } catch (error) {
    clearInterval(timer);
    start.disabled = false;
    bar.hidden = true;
    note.textContent = off ? "" : errorText(error);
  }
}

// Krok 2

const STATUS_ORDER = ["active", "uncertain", "marketing", "deleted"];
const SORTS = {
  status: (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status),
  last: (a, b) => b.last_seen.localeCompare(a.last_seen),
  messages: (a, b) => b.messages - a.messages,
  name: () => 0,
};

function matching({ search, status, decision }) {
  const words = search.toLowerCase().trim();
  return state.companies.filter((item) =>
    (!words || `${item.domain} ${item.name}`.toLowerCase().includes(words))
    && (!status || item.status === status || (status === "warned" && item.warnings.length))
    && (!decision || (item.decision || "none") === decision));
}

// Dopisuje do pozycji listy, ile firm pokaże po wybraniu, przy pozostałych filtrach.
function withCounts(name, options) {
  return options.map(([key, label]) => [key, `${label} (${matching({ ...filters, [name]: key }).length})`]);
}

function visible() {
  return matching(filters).sort((a, b) => SORTS[filters.sort](a, b) || a.domain.localeCompare(b.domain));
}

function setFilter(name, value) {
  filters[name] = value;
  // Po wyborze z listy klawisze znów sterują firmami.
  if (name !== "search") document.activeElement?.blur();
  shown = PAGE;
  render();
}

function viewDecide() {
  const rows = visible();
  if (!rows.some((item) => item.domain === current)) current = rows[0]?.domain ?? "";
  const open = state.companies.filter((item) => !item.decision).length;
  const search = el("input", { type: "search", value: filters.search, "data-key": "search",
    "aria-label": t("ui.search"), placeholder: t("ui.search"),
    onkeydown: (event) => { if (event.key === "Enter") event.target.blur(); }, oninput: (event) => setFilter("search", event.target.value) });
  const all = [["", t("ui.all")]];
  return [
    heading("decide.title", "decide.lead"),
    guideDecide(),
    el("p", { class: "muted" }, t("decide.keys")),
    el("div", { class: "bar" },
      el("div", { class: "row" }, search,
        el("label", {}, t("decide.status"), select(
          withCounts("status", all.concat(STATUS_ORDER.map((key) => [key, t(`status.${key}`)]), [["warned", t("filter.warned")]])),
          filters.status, (value) => setFilter("status", value), { "data-key": "f-status" })),
        el("label", {}, t("decide.filter"), select(
          withCounts("decision", all.concat([["none", t("decision.")]], DECISIONS.map((key) => [key, t(`decision.${key}`)]))),
          filters.decision, (value) => setFilter("decision", value), { "data-key": "f-decision" })),
        el("label", {}, t("decide.sort"), select(
          Object.keys(SORTS).map((key) => [key, t(`sort.${key}`)]),
          filters.sort, (value) => setFilter("sort", value), { "data-key": "f-sort" }))),
      el("div", { class: "row" },
        el("label", {}, el("input", { type: "checkbox", "data-key": "select-all",
          checked: rows.length > 0 && rows.every((item) => selected.has(item.domain)),
          onchange: (event) => selectAll(rows, event.target.checked) }), t("decide.select_all")),
        selected.size > 0 && [el("span", {}, t("decide.selected", { count: selected.size })),
          ["", ...DECISIONS].map((key) => button(t(`decision.${key}`), () => decide([...selected], key),
            { "data-key": `bulk-${key}` }))],
        history.length > 0 && button(t("ui.undo"), undo, { "data-key": "undo" }),
        button(t("ui.next"), () => go(3), { class: nextClass(), "data-key": "next" }))),
    el("p", { class: "muted" }, t("decide.shown", { shown: rows.length, total: state.companies.length, open })),
    el("ul", { class: "list" }, rows.slice(0, shown).map(decideRow)),
    more(rows.length) || (rows.length ? null : el("p", {}, t("ui.nothing"))),
  ];
}

function selectAll(rows, on) {
  for (const item of rows) on ? selected.add(item.domain) : selected.delete(item.domain);
  render();
}

function companyName(item) {
  return el("div", { class: "name" }, el("strong", {}, item.name || item.domain), " ",
    item.name && el("span", { class: "muted" }, item.domain));
}

function signs(item) {
  const parts = [t(`status.${item.status}`), item.evidence.map((key) => t(`evidence.${key}`)).join(", ")];
  if (item.last_seen) parts.push(t("company.meta", { messages: item.messages, last: item.last_seen }));
  if (item.subscription) {
    parts.push(t("company.payments",
      { payments: item.subscription.payments, cycle: t(`cycle.${item.subscription.cycle}`) }));
  }
  return el("div", { class: "muted" }, parts.filter(Boolean).join(" · "));
}

function warnings(item) {
  return item.warnings.map((key) => [el("span", { class: "tag bad" }, t(`warning.${key}`)), " "]);
}

function decideRow(item) {
  return el("li", { class: `item pick${item.domain === current ? " current" : ""}`, "data-domain": item.domain,
    onclick: () => { if (current !== item.domain) { current = item.domain; markCurrent(); } } },
    el("input", { type: "checkbox", checked: selected.has(item.domain), "data-key": `pick-${item.domain}`,
      "aria-label": item.domain, onchange: (event) => {
        event.target.checked ? selected.add(item.domain) : selected.delete(item.domain);
        render();
      } }),
    el("div", {}, companyName(item), signs(item),
      item.subject && el("div", { class: "muted name" }, `„${item.subject}”`), warnings(item),
      item.risk && item.decision === "delete" && el("div", {}, t(`risk.${item.risk}`)),
      item.letter && el("div", {}, `${t("decide.started")}: ${t(`state.${item.letter.state}`)}`)),
    el("div", { class: "actions", role: "group", "aria-label": `${t("decide.filter")}: ${item.domain}` },
      DECISIONS.map((key, index) => button(`${index + 1} ${t(`decision.${key}`)}`,
        () => decide([item.domain], item.decision === key ? "" : key),
        { "aria-pressed": String(item.decision === key), title: t(`decision.${key}.hint`),
          "data-key": `${key}-${item.domain}` }))));
}

function markCurrent() {
  for (const node of document.querySelectorAll(".item.pick")) {
    node.classList.toggle("current", node.dataset.domain === current);
  }
}

// Zmiana jest widoczna od razu, a zapisy idą po kolei. Dzięki temu szybkie
// naciskanie cyfr trafia zawsze we właściwą firmę.
function saveDecisions(changes) {
  const previous = {};
  for (const item of state.companies) {
    if (!(item.domain in changes)) continue;
    previous[item.domain] = item.decision;
    item.decision = changes[item.domain];
  }
  unsaved += 1;
  saving = saving.then(() => api("decide", { changes })).catch((error) => {
    if (!off) say(errorText(error));
  }).then(() => {
    unsaved -= 1;
    // Po błędzie odświeżenie przywraca to, co naprawdę jest w bazie.
    if (unsaved === 0) return refresh();
  }).catch(() => {});
  return previous;
}

function decide(domains, decision) {
  history.push(saveDecisions(Object.fromEntries(domains.map((domain) => [domain, decision]))));
  if (domains.length > 1) {
    selected.clear();
    say(t("decide.changed", { count: domains.length }));
  }
  render();
}

function undo() {
  const previous = history.pop();
  if (!previous) return;
  saveDecisions(previous);
  say(t("decide.undone"));
  const rows = visible();
  const index = rows.findIndex((item) => item.domain in previous);
  if (index >= 0) move(rows, index);
  else render();
}

// Następna widoczna firma bez decyzji, a gdy takiej nie ma: po prostu następna.
function nextCompany(rows, index) {
  const below = rows.slice(index + 1);
  return (below.find((item) => !item.decision) || below[0])?.domain;
}

function decideKeys(event) {
  if (step !== 2 || off || welcoming() || byId("dialog").open || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.matches("input:not([type=checkbox]), select, textarea")) return;
  const rows = visible();
  const index = rows.findIndex((item) => item.domain === current);
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    move(rows, index + (event.key === "ArrowDown" ? 1 : -1));
  } else if (/^[0-4]$/.test(event.key) && index >= 0) {
    const next = nextCompany(rows, index);
    decide([rows[index].domain], ["", ...DECISIONS][Number(event.key)]);
    if (event.key !== "0" && next) {
      const after = visible();
      move(after, after.findIndex((item) => item.domain === next));
    }
  } else if (event.key.toLowerCase() === "z") {
    undo();
  } else {
    return;
  }
  event.preventDefault();
}

function move(rows, index) {
  if (!rows[index]) return;
  current = rows[index].domain;
  if (index >= shown) shown += PAGE;
  // Fokus na przycisku innego wiersza myliłby, której firmy dotyczy klawisz.
  document.activeElement?.blur();
  render();
  document.querySelector(".item.current")?.scrollIntoView({ block: "center" });
}

// Krok 3

const GROUPS = ["batch", "single", "address", "form", "approved", "blocked"];

function groupOf(item) {
  if (item.letter || !["delete", "limit"].includes(item.decision)) return null;
  if (item.obstacle === null) return "approved";
  if (item.obstacle === "no_address" || item.obstacle === "bad_address") return "address";
  if (item.obstacle === "other_channel") return "form";
  if (item.obstacle === "not_approved") return item.single.length ? "single" : "batch";
  if (item.obstacle === "check_first" || item.obstacle === "todo") return "single";
  return "blocked";
}

function viewCheck() {
  const missing = !state.settings.email || !state.settings.full_name;
  const groups = Object.fromEntries(GROUPS.map((name) => [name, []]));
  for (const item of state.companies) groups[groupOf(item)]?.push(item);
  if (!groups[group].length) group = GROUPS.find((name) => groups[name].length) ?? group;
  const rows = groups[group];
  const any = GROUPS.some((name) => groups[name].length);
  return [
    heading("check.title", "check.lead"),
    guideCheck(groups, missing),
    missing && el("section", { class: "card" }, el("h3", {}, t("check.identity")), identityForm()),
    !any && el("p", { class: "card" }, t("check.none")),
    any && el("div", { class: "row" }, GROUPS.filter((name) => groups[name].length).map((name) =>
      button(`${t(`group.${name}`)} (${groups[name].length})`, () => { group = name; shown = PAGE; render(); },
        { "aria-pressed": String(name === group), "data-key": `g-${name}` })),
      button(t("ui.next"), () => go(4), { class: nextClass(), "data-key": "next" })),
    any && el("p", { class: "lead" }, t(`group.${group}.lead`)),
    any && group === "address" && lookupCard(),
    any && group === "batch" && !missing && el("p", {}, button(t("check.approve_all", { count: rows.length }),
      () => approveAll(rows), { class: "main", "data-key": "approve-all" })),
    el("ul", { class: "list" }, rows.slice(0, shown).map((item) => checkRow(item, missing))),
    more(rows.length),
  ];
}

function identityForm(done = () => {}) {
  const email = el("input", { type: "email", autocomplete: "email", value: state.settings.email, "data-key": "id-email" });
  const name = el("input", { autocomplete: "name", value: state.settings.full_name, "data-key": "id-name" });
  return el("form", { onsubmit: async (event) => {
    event.preventDefault();
    if (await act("settings", { email: email.value, full_name: name.value }, t("ui.saved"))) done();
  } }, field(t("load.email"), email), field(t("check.name"), name),
  el("button", { class: "main", "data-key": "id-save" }, t("ui.save")));
}

function lookupCard() {
  const allowed = state.settings.web_lookup === "1";
  return el("section", { class: "card" }, el("h3", {}, t("lookup.title")),
    el("p", {}, t("lookup.explain")), el("p", {}, t("lookup.privacy")),
    el("label", {}, el("input", { type: "checkbox", checked: allowed, "data-key": "consent",
      onchange: (event) => act("settings", { web_lookup: event.target.checked ? "1" : "" }) }), t("lookup.consent")),
    el("p", {}, button(t("lookup.start", { count: state.lookup_count }), () => runJob("lookup"),
      { disabled: !allowed || !state.lookup_count || job.running, "data-key": "lookup" })));
}

function siteLink(item) {
  // Podejrzany nadawca mógł podrobić domenę, więc nie prowadzimy na jego stronę.
  return item.warnings.length ? null : link(t("check.site"), `https://${item.domain}/`, { class: "button" });
}

function contactLine(item) {
  const contact = item.contact;
  if (!contact) return null;
  const label = contact.channel === "form" ? t("check.form_link") : t("check.source_link");
  return el("div", { class: "name" }, contact.email && [el("strong", {}, contact.email), " "],
    el("span", { class: "muted" }, `${t(`source.${contact.source}`)}, ${contact.source_date} `),
    contact.url && link(label, contact.url));
}

function checkRow(item, missing) {
  const waiting = item.obstacle === "check_first" || item.obstacle === "todo";
  const canApprove = item.obstacle === "not_approved" && !missing;
  const reasons = item.obstacle && !["not_approved", "no_address", "other_channel"].includes(item.obstacle)
    ? [t(`obstacle.${item.obstacle}`)] : [];
  return el("li", { class: "item" },
    el("div", {}, companyName(item),
      el("div", {}, el("span", { class: "tag" }, t(`template.${item.template}`)), " ", warnings(item)),
      contactLine(item),
      item.risk && el("div", {}, t(`risk.${item.risk}`)),
      item.single.filter((key) => key !== "risk").map((key) => el("div", { class: "muted" }, t(`single.${key}`))),
      reasons.map((text) => el("div", {}, text))),
    el("div", { class: "actions" },
      !missing && button(t("check.preview"), () => showPreview(item), { "data-key": `see-${item.domain}` }),
      ["address", "form"].includes(groupOf(item)) && siteLink(item),
      button(t(item.contact?.email ? "check.address" : "check.add_address"), () => editAddress(item),
        { "data-key": `address-${item.domain}` }),
      button(t("check.options"), () => editOptions(item), { "data-key": `options-${item.domain}` }),
      item.obstacle === "todo" && button(t("check.done_todo", { todo: item.todo }),
        () => setOptions(item, { todo_done: true }), { "data-key": `todo-${item.domain}` }),
      item.risk && !item.checked && (waiting || item.obstacle === "other_channel")
        && button(t("check.confirm_risk"), () => setOptions(item, { checked: true }), { "data-key": `risk-${item.domain}` }),
      canApprove && button(t("check.approve"), () => approve([item], false), { class: "main", "data-key": `ok-${item.domain}` }),
      item.obstacle === "other_channel" && !missing
        && button(t("simple.sent"), () => act("mark", { domain: item.domain, what: "sent" }, t("ui.saved")),
          { "data-key": `sent-${item.domain}` }),
      item.approved && button(t("check.unapprove"), () => act("unapprove", { domains: [item.domain] }),
        { "data-key": `no-${item.domain}` })));
}

const setOptions = (item, options) => act("options", { domain: item.domain, options }, t("ui.saved"));

async function approve(items, batch) {
  const addresses = Object.fromEntries(items.map((item) => [item.domain, item.contact.email]));
  await act("approve", { addresses, batch }, (result) => {
    const reasons = Object.values(result.skipped);
    if (!batch && reasons.length) return t("check.not_approved", { reason: t(`obstacle.${reasons[0]}`) });
    const count = reasons.length;
    return t("check.approved", { count: result.done.length }) + (count ? ` ${t("check.skipped", { count })}` : "");
  });
}

function approveAll(items) {
  openDialog(t("check.approve_title", { count: items.length }), el("p", {}, t("check.approve_text")),
    el("ul", { class: "log", tabindex: "0" }, items.map((item) => el("li", { class: "name" },
      `${item.domain}: ${item.contact.email} (${t(`template.${item.template}`)}) `,
      button(t("check.preview"), () => showPreview(item, () => approveAll(items)))))),
    buttons(button(t("check.approve_all", { count: items.length }),
      () => { closeDialog(); approve(items, true); }, { class: "main" })));
}

async function showPreview(item, back = closeDialog, kind = "first") {
  let letter;
  try {
    letter = await api("preview", { domain: item.domain, kind });
  } catch (error) {
    return say(errorText(error));
  }
  openDialog(t("preview.title", { domain: item.domain }), letterText(letter),
    el("div", { class: "row end" }, button(t("ui.close"), back, { class: "main" })));
}

function letterText(letter) {
  return [
    el("p", { class: "name" }, `${t("preview.to")}: `, el("strong", {}, letter.to || t("preview.no_address")), " ",
      letter.to && button(t("ui.copy"), () => copy(letter.to))),
    el("p", {}, `${t("preview.subject")}: `, el("strong", {}, letter.subject), " ",
      button(t("ui.copy"), () => copy(letter.subject))),
    el("p", {}, `${t("preview.body")}: `, button(t("simple.copy"), () => copy(letter.body))),
    el("pre", { tabindex: "0" }, letter.body),
  ];
}

function editAddress(item) {
  let channel = item.contact?.channel === "form" ? "form" : "email";
  const email = el("input", { type: "email", value: item.contact?.email ?? "", "data-key": "address-email" });
  const url = el("input", { type: "url", value: channel === "form" ? item.contact.url : "" });
  const emailPart = el("div", {}, pasteHelper(item, email), field(t("address.email"), email));
  const urlField = field(t("address.form_url"), url);
  const save = async (thenApprove) => {
    const data = { domain: item.domain, channel, email: channel === "email" ? email.value.trim() : "",
      url: channel === "form" ? url.value : "" };
    if (!(await act("contact", data, t("ui.saved")))) return;
    closeDialog();
    if (thenApprove) await approve([{ domain: item.domain, contact: { email: data.email } }], false);
  };
  // Zatwierdzenie sprawdza program: przy firmie wymagającej uwagi poprosi o potwierdzenie.
  const both = button(t("address.save_approve"), () => save(true), { class: "main", "data-key": "address-approve" });
  const show = () => {
    emailPart.hidden = channel !== "email";
    urlField.hidden = channel !== "form";
    both.hidden = channel !== "email" || !state.settings.email || !state.settings.full_name;
  };
  const picker = select([["email", t("address.by_email")], ["form", t("address.by_form")]], channel,
    (value) => { channel = value; show(); });
  show();
  openDialog(t("address.title", { domain: item.domain }), field(t("address.channel"), picker),
    emailPart, urlField, buttons(button(t("ui.save"), () => save(false), { "data-key": "address-save" }), both));
}

// Wyszukuje adresy we wklejonej polityce prywatności. Tekst zostaje na komputerze.
function pasteHelper(item, email) {
  const results = el("div", { role: "status" });
  const text = el("textarea", { rows: 4, "data-key": "address-page", oninput: async () => {
    const page = text.value.slice(0, MAX_PAGE);
    if (!page.trim()) return results.replaceChildren();
    try {
      const { addresses } = await api("find_address", { domain: item.domain, page });
      if (page !== text.value.slice(0, MAX_PAGE)) return; // W międzyczasie wklejono coś innego.
      results.replaceChildren(el("p", {}, t(addresses.length ? "address.found" : "address.not_found")),
        ...addresses.map((found) => el("p", { class: "name" },
          button(found.email, () => { email.value = found.email; email.focus(); }, { "data-key": `use-${found.email}` }), " ",
          found.privacy && el("span", { class: "tag good" }, t("address.near_privacy")))));
    } catch (error) {
      say(errorText(error));
    }
  } });
  const search = `https://www.google.com/search?q=${encodeURIComponent(`${item.domain} ${t("address.search_words")}`)}`;
  return [el("p", {}, t("address.how")),
    el("div", { class: "row" }, siteLink(item), link(t("address.search"), search, { class: "button" })),
    field(t("address.paste"), text), results];
}

function editOptions(item) {
  const options = {};
  const types = item.decision === "limit" ? ["objection"] : ["deletion", "intermediary"];
  const input = (name) => field(t(`options.${name}`), el("input", { value: item[name], maxlength: 500,
    oninput: (event) => { options[name] = event.target.value; } }));
  openDialog(t("options.title", { domain: item.domain }),
    field(t("options.template"), select(types.map((key) => [key, t(`template.${key}`)]), item.template,
      (value) => { options.template = value; })),
    field(t("options.language"), select([["pl", t("language.pl")], ["en", t("language.en")]], item.language,
      (value) => { options.language = value; })),
    input("todo"), input("brands"), input("scope"),
    buttons(button(t("ui.save"), async () => { if (await setOptions(item, options)) closeDialog(); }, { class: "main" })));
}

// Krok 4

function viewSend() {
  const ready = state.companies.filter((item) => item.obstacle === null);
  const waiting = state.companies.filter((item) => item.letter?.state === "opened");
  const mode = state.settings.mode;
  return [
    heading("send.title"),
    guideSend(ready, waiting),
    el("div", { class: "row" }, el("span", {}, t("send.ready", { count: ready.length, budget: state.budget, limit: state.daily_limit })),
      button(t("limit.change"), openLimit, { "data-key": "limit-change" })),
    el("div", { class: "row", role: "group", "aria-label": t("send.mode") }, el("strong", {}, t("send.mode")),
      ["gmail", "simple"].map((key) => button(t(`send.mode_${key}`), () => act("settings", { mode: key }),
        { "aria-pressed": String(mode === key), "data-key": `mode-${key}` }))),
    waiting.length > 0 && el("ul", { class: "list" }, waiting.map(openedRow)),
    mode === "gmail" && gmailCard(ready),
    mode === "simple" && simpleCard(ready.filter((item) => !item.letter)),
    trackCard(),
  ];
}

function openLimit() {
  const range = { safe: state.safe_limit, max: state.max_limit };
  const input = el("input", { type: "number", min: 1, max: range.max, step: 1, value: state.daily_limit, "data-key": "daily-limit" });
  const save = async (count) => { if (await act("settings", { daily_limit: String(count) }, t("ui.saved"))) closeDialog(); };
  openDialog(t("limit.title"), el("p", {}, t("limit.text", range)), field(t("limit.title"), input),
    el("p", { class: "notice" }, t("limit.warning", range)),
    buttons(button(t("ui.save"), () => {
      const count = wholeNumber(input, 1, range.max);
      if (count === null) return;
      if (count <= range.safe) save(count);
      else confirmDialog(t("limit.title"), t("limit.warning", range), t("limit.accept", { count }), () => save(count), true);
    }, { class: "main", "data-key": "limit-save" })));
}

function gmailCard(ready) {
  const limit = el("input", { type: "number", min: 1, max: state.max_limit, step: 1, value: Math.min(5, state.budget || 1), "data-key": "limit" });
  const word = el("input", { "data-key": "word", autocomplete: "off", "aria-label": t("send.unlock_word") });
  const tested = state.settings.email && state.settings.full_name;
  const busy = job.running;
  const stage = (name, done, ...content) => el("li", { class: "card" },
    el("h3", {}, t(`send.${name}`), " ", done && el("span", { class: "tag good" }, done)), ...content);
  return el("ol", { class: "stages" },
    stage("connect", gmail.connected && t("send.connected"), el("p", {}, t("send.connect_text")),
      el("div", { class: "row" },
        button(t("send.connect_button"), () => openWizard(1), { "data-key": "wizard", disabled: busy }),
        gmail.client && button(t("send.login_again"), () => runJob("login"), { "data-key": "login", disabled: busy }))),
    stage("test", state.test_sent && t("send.test_sent", { date: state.test_sent.slice(0, 10) }),
      el("p", {}, t("send.test_text")), !tested && identityForm(),
      button(t("send.test_button"), () => runJob("test_letter"),
        { "data-key": "test", disabled: !gmail.connected || !tested || busy })),
    stage("trial", state.trials > 0 && t("send.trial_count", { count: state.trials }), el("p", {}, t("send.trial_text")),
      button(t("send.trial_button"), () => runJob("trial"), { "data-key": "trial",
        disabled: !gmail.connected || !ready.some((item) => !item.letter) || !state.trial_room || busy }),
      !ready.length && !state.trials && el("p", {}, t("send.trial_nothing"), " ",
        button(t("guide.next", { step: 3 }), () => go(3), { "data-key": "trial-back" }))),
    stage("unlock", state.unlocked && t("send.unlocked"), !state.unlocked && [el("p", {}, t("send.unlock_text")),
      el("form", { class: "row", onsubmit: (event) => { event.preventDefault(); act("unlock", { word: word.value }, t("send.unlocked")); } },
        word, el("button", { "data-key": "unlock", disabled: !state.trials }, t("send.unlock_button")))]),
    stage("go", null, el("p", {}, t("send.go_text")),
      el("div", { class: "row" }, el("label", {}, t("send.how_many"), limit),
        button(t("send.go_button"), () => {
          const wanted = wholeNumber(limit, 1, state.max_limit);
          if (wanted === null) return;
          const count = Math.min(wanted, ready.length, state.budget);
          confirmDialog(t("send.go"), t("send.confirm", { count }), t("send.go_button"), () => runJob("send", { limit: count }));
        }, { class: "main", "data-key": "send",
          disabled: !gmail.connected || !state.unlocked || !ready.length || !state.budget || busy }))));
}

function simpleCard(ready) {
  return el("section", {}, el("p", { class: "lead" }, t("simple.lead")),
    el("ul", { class: "list" }, ready.slice(0, shown).map((item) => el("li", { class: "item" },
      el("div", {}, companyName(item), el("div", { class: "name" }, item.contact.email)),
      el("div", { class: "actions" }, sendButtons(item))))), more(ready.length));
}

function sendButtons(item, kind = "first") {
  return [["gmail", "simple.gmail"], ["mailto", "simple.mail"], ["copy", "simple.copy"]].map(([how, label]) =>
    button(t(label), () => openLetter(item, how, kind), { "data-key": `${how}-${kind}-${item.domain}` }));
}

async function openLetter(item, how, kind) {
  // Kartę otwieramy od razu po kliknięciu, inaczej przeglądarka ją zablokuje.
  const tab = how === "gmail" ? window.open("about:blank", "_blank") : null;
  if (tab) tab.opener = null;
  const letter = await act("open", { domain: item.domain, how, kind });
  if (!letter) return tab?.close();
  if (tab && letter.link) {
    tab.location.replace(letter.link);
    return;
  }
  tab?.close();
  const note = !letter.link ? how !== "copy" && t("simple.too_long") : how === "gmail" && t("simple.pop_up");
  openDialog(t("preview.title", { domain: item.domain }), note && el("p", { class: "notice" }, note),
    letter.link && el("p", {}, link(t("simple.open_now"), letter.link, { class: "button" })), letterText(letter),
    el("div", { class: "row end" }, button(t("ui.close"), closeDialog, { class: "main" })));
}

function markButton(label, item, what, options = {}) {
  return button(t(label), () => act("mark", { domain: item.domain, what }, options.done || t("ui.saved")),
    { class: options.class, "data-key": `${what}-${item.domain}` });
}

function openedRow(item) {
  return el("li", { class: "item warn" },
    el("div", {}, companyName(item), el("div", { class: "name" }, item.letter.address), t("state.opened")),
    el("div", { class: "actions" }, markButton("simple.sent", item, "sent", { class: "main" }),
      markButton("simple.not_sent", item, "undo"), sendButtons(item)));
}

function trackCard() {
  const rows = state.companies.filter((item) => item.letter && item.letter.state !== "opened");
  const overdue = state.companies.filter((item) => item.reminder_ready);
  const order = ["in_progress", "error", "draft_deleted", "draft", "sent", "bounced", "replied", "closed"];
  rows.sort((a, b) => order.indexOf(a.letter.state) - order.indexOf(b.letter.state)
    || a.letter.sent_at.localeCompare(b.letter.sent_at));
  return el("section", {}, el("h2", {}, t("track.title")), el("p", { class: "lead" }, t("track.lead")),
    overdue.length > 0 && state.settings.mode === "gmail" && gmail.connected && el("div", { class: "card" },
      el("p", {}, t("track.remind_text")), button(t("track.remind", { count: overdue.length }),
        () => runJob("remind"), { "data-key": "remind", disabled: job.running })),
    el("ul", { class: "list" }, rows.slice(0, shown).map(trackRow)),
    rows.length ? more(rows.length) : el("p", {}, t("ui.nothing")));
}

function trackRow(item) {
  const { letter, reminder } = item;
  const bad = ["in_progress", "error", "bounced", "draft_deleted"].includes(letter.state);
  return el("li", { class: "item" },
    el("div", {}, companyName(item), el("div", { class: "name" }, letter.address),
      el("div", {}, el("span", { class: `tag${bad ? " bad" : letter.state === "replied" ? " good" : ""}` }, t(`state.${letter.state}`)), " ",
        letter.overdue && el("span", { class: "tag bad" }, t("track.overdue")), " ",
        letter.sent_at && el("span", { class: "muted" }, t("track.sent_at", { date: letter.sent_at.slice(0, 10), due: letter.due }))),
      letter.state === "in_progress" && el("div", {}, t("track.unknown")),
      letter.state === "draft_deleted" && el("div", {}, t("obstacle.state_draft_deleted")),
      letter.state === "draft" && item.obstacle && el("div", {}, t(`obstacle.${item.obstacle}`)),
      reminder && el("div", {}, `${t("track.reminder")}: ${t(`state.${reminder.state}`)}`)),
    el("div", { class: "actions" }, trackActions(item)));
}

function trackActions(item) {
  const { letter, reminder } = item;
  const undo = (label) => markButton(label, item, "undo", { done: t("track.undo_note") });
  const actions = {
    in_progress: () => [markButton("track.really_sent", item, "sent"), undo("track.undo")],
    error: () => [undo("track.undo")],
    draft_deleted: () => [markButton("track.really_sent", item, "sent"), undo("track.undo")],
    draft: () => [markButton("track.really_sent", item, "sent"), undo("track.undo_draft")],
    sent: () => [markButton("track.replied", item, "replied"), markButton("track.bounced", item, "bounced"),
      markButton("track.closed", item, "closed"), item.reminder_ready && sendButtons(item, "reminder")],
    bounced: () => [markButton("track.retry", item, "retry", { done: t("track.retry_done") }),
      markButton("track.reopen", item, "reopen")],
    replied: () => [markButton("track.closed", item, "closed"), markButton("track.reopen", item, "reopen")],
    closed: () => [markButton("track.reopen", item, "reopen")],
  }[letter.state]();
  if (reminder && ["draft", "opened", "in_progress"].includes(reminder.state)) {
    actions.push(markButton("track.reminder_sent", item, "reminder_sent"));
  }
  if (reminder && reminder.state !== "sent") {
    actions.push(button(`${t("track.reminder")}: ${t("track.undo_draft")}`,
      () => act("mark", { domain: item.domain, what: "reminder_undo" }, t("track.undo_note"))));
  }
  return actions;
}

// Kreator Gmaila

function openWizard(number) {
  const total = 9;
  const params = { email: state.settings.email || "…" };
  const next = button(t("ui.next"), () => openWizard(number + 1), { class: "main" });
  const content = [el("p", {}, t(`wizard.${number}`, params))];
  if (WIZARD_LINKS[number]) content.push(el("p", {}, link(t("wizard.open"), WIZARD_LINKS[number], { class: "button" })));
  if (number === 1 && !state.settings.email) content.push(identityForm(() => openWizard(2)));
  if (number === 6) {
    content.push(el("pre", {}, SCOPE), button(t("ui.copy"), () => copy(SCOPE)), el("p", { class: "muted" }, t("wizard.6b")));
  }
  if (number === 8) content.push(clientFile(next));
  if (number === 9) content.push(el("p", {}, t("wizard.9b")));
  openDialog(t("wizard.title", { step: number, total }), content,
    el("div", { class: "row end" }, button(t("ui.close"), closeDialog),
      number > 1 && button(t("ui.back"), () => openWizard(number - 1)),
      number < total ? next : button(t("wizard.login"), () => { closeDialog(); runJob("login"); }, { class: "main" })));
}

function clientFile(next) {
  const note = el("p", { role: "status" }, gmail.client ? t("wizard.file_ok") : "");
  next.disabled = !gmail.client;
  const input = el("input", { type: "file", accept: ".json,application/json", onchange: async () => {
    const file = input.files[0];
    if (!file) return;
    try {
      await api("client_file", { text: file.size < 20000 ? await file.text() : "" });
      gmail.client = true;
      note.textContent = t("wizard.file_ok");
      next.disabled = false;
    } catch (error) {
      note.textContent = errorText(error);
      next.disabled = true;
    }
  } });
  return el("div", {}, field(t("wizard.file"), input), note);
}

// Ustawienia

function openSettings() {
  const domain = el("input", { "aria-label": t("settings.domain"), placeholder: t("settings.domain") });
  const protect = async (name, add) => { if (await act("protect", { domain: name, add }, t("ui.saved"))) openSettings(); };
  openDialog(t("settings.title"), identityForm(),
    field(t("settings.letters"), select([["auto", t("settings.auto")], ["pl", t("language.pl")], ["en", t("language.en")]],
      state.settings.letter_language || "auto", (value) => act("settings", { letter_language: value }, t("ui.saved")))),
    el("h3", {}, t("settings.protected")), el("p", { class: "muted" }, t("settings.protected_text")),
    el("ul", {}, state.protected.map((name) => el("li", {}, `${name} `, button(t("settings.remove"), () => protect(name, false))))),
    el("form", { class: "row", onsubmit: (event) => { event.preventDefault(); protect(domain.value, true); } },
      domain, el("button", {}, t("settings.add"))),
    el("h3", {}, t("settings.base")), el("p", { class: "muted" }, t("settings.base_text", { date: state.base_date })),
    button(t("settings.update"), () => { closeDialog(); runJob("update_base"); }),
    el("h3", {}, "Gmail"), button(t("settings.logout"), logout),
    el("h3", {}, t("settings.delete")), el("p", { class: "muted name" }, t("settings.delete_text", { folder: state.data_folder })),
    button(t("settings.delete"), () => confirmDialog(t("settings.delete"), t("settings.delete_confirm"),
      t("settings.delete"), () => finish("delete_data"), true), { class: "danger" }),
    el("h3", {}, t("settings.support")), el("p", { class: "muted" }, t("settings.support_text")),
    link(t("settings.support_button"), SPONSOR, { class: "button" }),
    el("div", { class: "row end" }, button(t("settings.welcome"), () => { closeDialog(); act("settings", { welcome: "" }); }),
      button(t("settings.quit"), () => finish("quit")),
      button(t("ui.close"), closeDialog, { class: "main" })));
}

async function logout() {
  const result = await act("logout");
  if (!result) return;
  gmail = { connected: false, client: false };
  render();
  say(t(result.revoked === false ? "settings.logout_failed" : "settings.logged_out"));
}

async function finish(name) {
  try {
    const result = await api(name);
    turnOff(name === "quit" ? "app.quit_done" : result.token === "failed" ? "app.deleted_token" : "app.deleted");
  } catch (error) {
    if (!off) say(errorText(error));
  }
}

// Start

async function begin() {
  texts = await (await fetch("/texts.json")).json();
  await refresh();
  if (state.companies.length) step = 2;
  render();
  document.addEventListener("keydown", decideKeys);
  job = await api("job");
  if (job.running) poll();
  // Brak magazynu haseł nie przeszkadza w pozostałych krokach.
  gmail = await api("gmail_status").catch(() => gmail);
  render();
  // Znak życia: program sam się wyłącza godzinę po zamknięciu okna.
  setInterval(() => { if (!off) api("job").catch(() => {}); }, 60000);
}

begin();
