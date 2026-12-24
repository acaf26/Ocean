"""The page of the Ocean window (window.py serves it). One file, no outside
resources: nothing is fetched from the network. __TOKEN__ is the launch's
token, put in by the server."""

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ocean</title>
<style>
:root {
  --bg: #f4f7f9; --panel: #ffffff; --ink: #14212b; --soft: #5b6b78; --line: #d9e1e7;
  --accent: #0b6e8f; --accent-ink: #ffffff; --warn: #a4490b; --bad: #b3261e; --good: #1d6b3a;
  --user: #e3f0f5; --radius: 12px;
}
@media (prefers-color-scheme: dark) {
  :root { --bg: #0f171d; --panel: #18232b; --ink: #e8eef2; --soft: #9aabb8; --line: #2a3945;
    --accent: #4fb3d4; --accent-ink: #06212b; --warn: #f0a868; --bad: #f2867f; --good: #7fd19b; --user: #1f3540; }
}
* { box-sizing: border-box; }
html, body { height: 100%; margin: 0; }
body { background: var(--bg); color: var(--ink); font: 15px/1.5 "Segoe UI", system-ui, -apple-system, Arial, sans-serif;
  display: flex; flex-direction: column; }
button, input, select { font: inherit; color: inherit; }
header { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: var(--panel);
  border-bottom: 1px solid var(--line); }
header h1 { font-size: 17px; margin: 0; letter-spacing: .02em; }
header .grow { flex: 1; }
.tabs { display: flex; gap: 4px; }
.tabs button { border: 0; background: none; padding: 6px 12px; border-radius: 8px; color: var(--soft); cursor: pointer; }
.tabs button[aria-selected="true"] { background: var(--user); color: var(--ink); font-weight: 600; }
.quiet { border: 1px solid var(--line); background: var(--panel); border-radius: 8px; padding: 5px 10px; cursor: pointer; }
main { flex: 1; min-height: 0; display: flex; flex-direction: column; }
section { flex: 1; min-height: 0; display: none; flex-direction: column; }
section.on { display: flex; }
#log { flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 10px; }
.msg { max-width: 82%; padding: 9px 13px; border-radius: var(--radius); white-space: pre-wrap; overflow-wrap: anywhere; }
.msg.me { align-self: flex-end; background: var(--user); }
.msg.ocean { align-self: flex-start; background: var(--panel); border: 1px solid var(--line); }
.msg.err { align-self: flex-start; background: var(--panel); border: 1px solid var(--bad); color: var(--bad); }
.msg.note { align-self: center; color: var(--soft); font-size: 13px; padding: 2px 8px; }
details.steps { align-self: flex-start; max-width: 92%; color: var(--soft); font-size: 13px; }
details.steps pre { margin: 6px 0 0; padding: 8px 10px; background: var(--panel); border: 1px solid var(--line);
  border-radius: 8px; white-space: pre-wrap; overflow-wrap: anywhere; direction: ltr; text-align: left;
  font: 12px/1.45 Consolas, ui-monospace, monospace; max-height: 240px; overflow: auto; }
.empty { margin: auto; text-align: center; color: var(--soft); max-width: 460px; }
.empty b { display: block; color: var(--ink); font-size: 18px; margin-bottom: 6px; }
footer { background: var(--panel); border-top: 1px solid var(--line); padding: 10px 16px 12px; }
.row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
#ask { flex: 1; min-width: 180px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--bg); }
#ask:focus, input:focus, select:focus, button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.go { background: var(--accent); color: var(--accent-ink); border: 0; border-radius: 10px; padding: 10px 16px;
  font-weight: 600; cursor: pointer; }
.go[disabled], .quiet[disabled] { opacity: .5; cursor: default; }
.mic { width: 42px; height: 42px; border-radius: 50%; border: 1px solid var(--line); background: var(--bg); cursor: pointer;
  display: grid; place-items: center; }
.mic svg { width: 20px; height: 20px; fill: currentColor; }
.mic.live { background: var(--bad); color: #fff; border-color: var(--bad); animation: pulse 1.2s ease-in-out infinite; }
@keyframes pulse { 50% { box-shadow: 0 0 0 8px rgba(179, 38, 30, .18); } }
@media (prefers-reduced-motion: reduce) { .mic.live { animation: none; } }
.under { margin-top: 8px; font-size: 13px; color: var(--soft); gap: 12px; }
.under select, .under input { padding: 3px 6px; border: 1px solid var(--line); border-radius: 6px; background: var(--bg); }
.where b { color: var(--ink); font-weight: 600; }
.pane { overflow-y: auto; padding: 16px; display: grid; gap: 16px; align-content: start; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px 16px; }
.card h2 { font-size: 15px; margin: 0 0 4px; }
#modelNotes p { margin: 10px 0 0; }
.card p { margin: 0 0 10px; color: var(--soft); font-size: 13px; }
.item { display: flex; gap: 10px; align-items: center; padding: 8px 0; border-top: 1px solid var(--line); flex-wrap: wrap; }
.item .name { font-weight: 600; direction: ltr; unicode-bidi: isolate; }
.item .what { flex: 1; min-width: 160px; color: var(--soft); font-size: 13px; }
.item input[type=password] { flex: 1; min-width: 160px; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px;
  background: var(--bg); direction: ltr; }
.tag { font-size: 12px; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--line); color: var(--soft); white-space: nowrap; }
.tag.good { color: var(--good); border-color: var(--good); }
.tag.warn { color: var(--warn); border-color: var(--warn); }
.tag.bad { color: var(--bad); border-color: var(--bad); }
#job { display: none; padding: 8px 16px; background: var(--user); font-size: 13px; }
#job.on { display: block; }
#job.bad { color: var(--bad); }
[dir=rtl] .msg.me { align-self: flex-start; }
[dir=rtl] .msg.ocean, [dir=rtl] .msg.err, [dir=rtl] details.steps { align-self: flex-end; }
</style>
</head>
<body>
<header>
  <h1>Ocean</h1>
  <div class="tabs" role="tablist">
    <button role="tab" data-tab="talk" aria-selected="true" data-t="tabTalk"></button>
    <button role="tab" data-tab="models" aria-selected="false" data-t="tabModels"></button>
    <button role="tab" data-tab="keys" aria-selected="false" data-t="tabKeys"></button>
    <button role="tab" data-tab="speech" aria-selected="false" data-t="tabSpeech"></button>
  </div>
  <div class="grow"></div>
  <button class="quiet" id="voice" type="button" aria-pressed="true"></button>
  <button class="quiet" id="lang" type="button"></button>
</header>
<div id="job" role="status"></div>
<main>
  <section id="talk" class="on">
    <div id="log" aria-live="polite">
      <div class="empty" id="empty"><b data-t="emptyTitle"></b><span data-t="emptyBody"></span></div>
    </div>
    <footer>
      <form class="row" id="form">
        <button class="mic" id="mic" type="button" data-title="micTitle">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15a3.5 3.5 0 0 0 3.5-3.5v-6a3.5 3.5 0 0 0-7 0v6A3.5 3.5 0 0 0 12 15zm6-3.5a1 1 0 1 0-2 0 4 4 0 0 1-8 0 1 1 0 1 0-2 0 6 6 0 0 0 5 5.9V20H8.5a1 1 0 1 0 0 2h7a1 1 0 1 0 0-2H13v-2.6a6 6 0 0 0 5-5.9z"/></svg>
        </button>
        <input id="ask" autocomplete="off" data-ph="askPh" dir="auto">
        <button class="go" id="send" type="submit" data-t="send"></button>
        <button class="quiet" id="stop" type="button" data-t="stop" hidden></button>
      </form>
      <div class="row under">
        <label><span data-t="mode"></span>
          <select id="mode">
            <option value="dry-run" data-t="modeDry"></option>
            <option value="background" data-t="modeBg"></option>
          </select>
        </label>
        <input id="app" data-ph="appPh" hidden size="14" dir="ltr">
        <span class="where" id="where"></span>
      </div>
    </footer>
  </section>
  <section id="models"><div class="pane">
    <div class="card"><h2 data-t="modelsTitle"></h2><p data-t="modelsBody"></p><div id="modelRows"></div><div id="modelNotes"></div></div>
    <div class="card"><h2 data-t="localTitle"></h2><p id="localBody"></p><div id="localRows"></div></div>
  </div></section>
  <section id="keys"><div class="pane">
    <div class="card"><h2 data-t="keysTitle"></h2><p data-t="keysBody"></p><div id="keyRows"></div></div>
  </div></section>
  <section id="speech"><div class="pane">
    <div class="card"><h2 data-t="speechTitle"></h2><p data-t="speechBody"></p><div id="speechRows"></div></div>
  </div></section>
</main>
<script>
"use strict";
const TOKEN = "__TOKEN__";
const T = {
  en: {
    tabTalk: "Ask", tabModels: "Model", tabKeys: "API keys", tabSpeech: "Speech",
    emptyTitle: "What should Ocean do?",
    emptyBody: "Type a request or press the microphone. In dry-run Ocean looks at the screen and shows what it would do; it does not click or type.",
    askPh: "Type a request, then Enter", send: "Send", stop: "Stop", micTitle: "Speak a request",
    micStop: "Stop recording", mode: "Mode: ", modeDry: "dry-run (only looks)", modeBg: "background (inside one app)",
    appPh: "app, e.g. notepad",
    whereLocal: "Model {m}. The screen stays on this computer.", whereNone: "Model {m}. A scripted demo: nothing is sent.",
    whereTo: "Model {m}. The screen is sent to {w}.",
    working: "Working…", listening: "Listening. Say what you want done, then press the microphone again.",
    transcribing: "Transcribing on this computer…", spoken: "(spoken request)", steps: "Details",
    done: "Done.", failed: "The task did not finish.", stopped: "Stopped.",
    modelsTitle: "Model", modelsBody: "The model that looks at the screen and plans each step. The next task uses the one you pick, and it is told what the earlier tasks did.",
    modelsHint: "A provider appears here once its key is saved in the API keys tab. A local model appears once it is downloaded below.",
    loading: "Checking with Ollama…",
    use: "Use", current: "current", toThis: "stays on this computer", toNowhere: "nothing is sent", toCompany: "screen goes to {w}",
    localTitle: "Local models (Ollama)", localBodyOn: "Models that run on this computer and can see the screen, newest of each family. This computer has {g} GB of memory.",
    localBodyOff: "Ollama is not running on this computer. Install it from ollama.com and open this tab again.",
    download: "Download", downloaded: "downloaded", gone: "no longer offered",
    size: "{d} GB download, about {n} GB of memory",
    keysTitle: "API keys", keysBody: "Paste the key of a provider you use. It is saved in Windows Credential Manager for your Windows account, on this computer only, and is never shown again.",
    save: "Save", remove: "Remove", keyPh: "paste the key", keySaved: "saved", keyNone: "not saved", keyEnv: "from an environment variable",
    speechTitle: "Speech", speechBody: "A spoken request is transcribed on this computer by one of these models; the recording is not sent anywhere. For Hebrew, download whisper:ivrit-turbo. Download one model only.",
    mb: "{m} MB download", ready: "downloaded",
    jobRun: "Downloading {n}: {l}", jobDone: "{n} is downloaded.", jobBad: "{n} was not downloaded: {e}",
    lost: "Ocean was closed. Open it again from the Start menu.",
    voiceOn: "Voice: on", voiceOff: "Voice: off",
    noHebrewVoice: "Windows has no Hebrew voice installed, so the answer was not read aloud. To add one: Windows Settings, Time & language, Speech, Add voices, Hebrew. Then open Ocean again.",
  },
  he: {
    tabTalk: "בקשה", tabModels: "מודל", tabKeys: "מפתחות", tabSpeech: "דיבור",
    emptyTitle: "מה Ocean צריך לעשות?",
    emptyBody: "אפשר להקליד בקשה או ללחוץ על המיקרופון. במצב dry-run Ocean מסתכל על המסך ומראה מה היה עושה, בלי ללחוץ ובלי להקליד.",
    askPh: "הקלידו בקשה ולחצו Enter", send: "שליחה", stop: "עצירה", micTitle: "בקשה בדיבור",
    micStop: "סיום ההקלטה", mode: "מצב: ", modeDry: "dry-run (רק מסתכל)", modeBg: "background (בתוך תוכנה אחת)",
    appPh: "תוכנה, למשל notepad",
    whereLocal: "מודל {m}. המסך נשאר במחשב הזה.", whereNone: "מודל {m}. הדגמה מוכנה מראש: שום דבר לא נשלח.",
    whereTo: "מודל {m}. המסך נשלח אל {w}.",
    working: "עובד…", listening: "מקשיב. אמרו מה לעשות, ואז לחצו שוב על המיקרופון.",
    transcribing: "מתמלל במחשב הזה…", spoken: "(בקשה בדיבור)", steps: "פרטים",
    done: "בוצע.", failed: "המשימה לא הסתיימה.", stopped: "נעצר.",
    modelsTitle: "מודל", modelsBody: "המודל שמסתכל על המסך ומתכנן כל צעד. המשימה הבאה תשתמש במודל שתבחרו, והוא יקבל את מה שנעשה במשימות הקודמות.",
    modelsHint: "ספק מופיע כאן אחרי ששומרים את המפתח שלו בלשונית מפתחות. מודל מקומי מופיע אחרי שמורידים אותו למטה.",
    loading: "בודק מול Ollama…",
    use: "בחירה", current: "הנוכחי", toThis: "נשאר במחשב הזה", toNowhere: "שום דבר לא נשלח", toCompany: "המסך נשלח אל {w}",
    localTitle: "מודלים מקומיים (Ollama)", localBodyOn: "מודלים שרצים במחשב הזה ורואים את המסך, הגרסה האחרונה מכל משפחה. במחשב הזה יש {g} ג'יגה זיכרון.",
    localBodyOff: "Ollama לא רץ במחשב הזה. מתקינים אותו מ־ollama.com ופותחים את הלשונית שוב.",
    download: "הורדה", downloaded: "הורד", gone: "כבר לא מוצע",
    size: "הורדה של {d} ג'יגה, כ־{n} ג'יגה זיכרון",
    keysTitle: "מפתחות API", keysBody: "מדביקים את המפתח של ספק שמשתמשים בו. הוא נשמר ב־Windows Credential Manager של חשבון הווינדוס שלך, במחשב הזה בלבד, ולא מוצג שוב.",
    save: "שמירה", remove: "מחיקה", keyPh: "הדביקו את המפתח", keySaved: "שמור", keyNone: "לא שמור", keyEnv: "ממשתנה סביבה",
    speechTitle: "דיבור", speechBody: "בקשה בדיבור מתומללת במחשב הזה על ידי אחד מהמודלים האלה, וההקלטה לא נשלחת לשום מקום. לעברית מורידים את whisper:ivrit-turbo. כדאי להוריד מודל אחד בלבד.",
    mb: "הורדה של {m} מגה", ready: "הורד",
    jobRun: "מוריד את {n}: {l}", jobDone: "{n} הורד.", jobBad: "{n} לא הורד: {e}",
    lost: "Ocean נסגר. פותחים אותו שוב מתפריט התחל.",
    voiceOn: "קול: פועל", voiceOff: "קול: כבוי",
    noHebrewVoice: "בווינדוס לא מותקן קול בעברית, ולכן התשובה לא הוקראה. להוספה: הגדרות ווינדוס, זמן ושפה, דיבור, הוספת קולות, עברית. אחר כך פותחים את Ocean שוב.",
  },
};
let lang = (localStorage.getItem("ocean-lang") || ((navigator.language || "").startsWith("he") ? "he" : "en"));
const $ = (id) => document.getElementById(id);
const t = (key, vars) => (T[lang][key] || T.en[key] || key).replace(/\{(\w)\}/g, (_, k) => (vars || {})[k]);
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

function paint() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "he" ? "rtl" : "ltr";
  document.querySelectorAll("[data-t]").forEach((e) => { e.textContent = t(e.dataset.t); });
  document.querySelectorAll("[data-ph]").forEach((e) => { e.placeholder = t(e.dataset.ph); });
  $("lang").textContent = lang === "he" ? "English" : "עברית";
  $("voice").textContent = t(voiceOn ? "voiceOn" : "voiceOff");
  $("voice").setAttribute("aria-pressed", String(voiceOn));
  $("voice").hidden = !window.speechSynthesis;
  paintState();
}
// Answers are read aloud by a voice installed in Windows. Only a voice that
// runs on this computer is used: Edge's online voices send the text away.
let voiceOn = true, toldNoHebrew = false;
function pickVoice(hebrew) {
  const all = (window.speechSynthesis ? speechSynthesis.getVoices() : []).filter((v) => v.localService);
  const want = hebrew ? ["he", "iw"] : ["en"];
  return all.find((v) => want.some((w) => (v.lang || "").toLowerCase().startsWith(w))) || null;
}
function speak(text) {
  if (!voiceOn || !window.speechSynthesis) return;
  const hebrew = /[\u0590-\u05FF]/.test(text);
  const voice = pickVoice(hebrew);
  if (!voice) {
    if (hebrew && !toldNoHebrew) { toldNoHebrew = true; say("note", t("noHebrewVoice")); }
    return;
  }
  try {
    const u = new SpeechSynthesisUtterance(text);
    u.voice = voice; u.lang = voice.lang;
    speechSynthesis.speak(u);
  } catch (e) { /* the answer is on the screen either way */ }
}
function hush() { if (window.speechSynthesis) speechSynthesis.cancel(); }
if (window.speechSynthesis) speechSynthesis.getVoices();  // Edge fills the list after the first ask
$("voice").onclick = () => { voiceOn = !voiceOn; if (!voiceOn) hush(); paint(); };
$("lang").onclick = () => { lang = lang === "he" ? "en" : "he"; localStorage.setItem("ocean-lang", lang); paint(); loadTab(tab); };

async function api(path, body) {
  const opts = { headers: { "X-Ocean-Token": TOKEN } };
  if (body !== undefined) { opts.method = "POST"; opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
  return data;
}

// ---------------------------------------------------------------- the task
let state = { running: false, total: 0 };
let seen = 0;         // lines of the current run already shown
let turn = null;      // { steps: <pre>, box: <details>, status: <div> } of the run on screen
let lastJob = "";

function say(cls, text) {
  $("empty").hidden = true;
  const m = el("div", "msg " + cls, text); m.dir = "auto";
  $("log").appendChild(m); m.scrollIntoView({ block: "end" });
  return m;
}
function begin(text) {
  hush();
  say("me", text);
  const status = say("note", t("working"));
  const box = el("details", "steps"); box.appendChild(el("summary", null, t("steps")));
  const steps = el("pre"); box.appendChild(steps); $("log").appendChild(box);
  turn = { steps, box, status, answered: false };
  seen = 0;
}
function show(line) {
  if (!turn) return;
  if (line.startsWith("say: ")) { say("ocean", line.slice(5)); speak(line.slice(5)); turn.answered = true; return; }
  if (line.startsWith("error: ")) { say("err", line.slice(7)); turn.answered = true; return; }
  turn.steps.textContent += line + "\n";
}
function paintState() {
  const s = state;
  const w = s.where === "this computer" ? "whereLocal" : s.where === "nowhere" ? "whereNone" : "whereTo";
  $("where").textContent = s.model ? t(w, { m: s.model, w: s.where }) : "";
  $("send").disabled = !!s.running; $("ask").disabled = !!s.running;
  $("stop").hidden = !s.running;
  const mic = $("mic");
  mic.classList.toggle("live", !!s.recording);
  mic.disabled = !!s.running && !s.recording;
  mic.title = t(s.recording ? "micStop" : "micTitle"); mic.setAttribute("aria-label", mic.title);
  if (turn && s.running) {
    turn.status.textContent = s.recording ? t("listening")
      : s.kind === "talk" && seenRecorded && !seenTask ? t("transcribing") : t("working");
  }
  const job = s.job, bar = $("job");
  if (job) {
    const text = job.running ? t("jobRun", { n: job.name, l: job.line }) : job.error ? t("jobBad", { n: job.name, e: job.error }) : t("jobDone", { n: job.name });
    bar.textContent = text; bar.className = "on" + (job.error ? " bad" : "");
    const key = job.name + job.running + job.error;
    if (!job.running && key !== lastJob) loadTab(tab);
    lastJob = key;
  }
}
let seenRecorded = false, seenTask = false, wasRunning = false, lost = false;
async function poll() {
  try {
    const s = await api("/api/state?from=" + seen);
    lost = false;
    for (const line of s.lines) {
      if (line.startsWith("recorded ")) seenRecorded = true;
      if (/^c\d|ok=/.test(line)) seenTask = true;
      show(line);
    }
    seen = s.total; state = s;
    if (wasRunning && !s.running && turn) {
      turn.status.textContent = s.code === 0 ? t("done") : stoppedByUser ? t("stopped") : t("failed");
      if (s.code !== 0 && !turn.answered) turn.box.open = true;
      $("log").append(turn.status, turn.box); turn.status.scrollIntoView({ block: "end" });
      turn = null; stoppedByUser = false; $("ask").focus();
    }
    wasRunning = s.running;
    paintState();
  } catch (e) {
    if (!lost) { lost = true; say("err", t("lost")); }
  }
}
let stoppedByUser = false;
function runArgs() { return { mode: $("mode").value, app: $("app").value }; }
$("mode").onchange = () => { $("app").hidden = $("mode").value !== "background"; };
$("form").onsubmit = async (ev) => {
  ev.preventDefault();
  const text = $("ask").value.trim();
  if (!text || state.running) return;
  try {
    await api("/api/task", Object.assign({ text }, runArgs()));
    $("ask").value = ""; seenRecorded = seenTask = false; begin(text); wasRunning = true; await poll();
  } catch (e) { say("err", e.message); }
};
$("mic").onclick = async () => {
  try {
    if (state.recording) { await api("/api/talk/stop", {}); return; }
    if (state.running) return;
    await api("/api/talk", runArgs());
    seenRecorded = seenTask = false; begin(t("spoken")); wasRunning = true; await poll();
  } catch (e) { say("err", e.message); }
};
$("stop").onclick = async () => { stoppedByUser = true; hush(); try { await api("/api/stop", {}); } catch (e) { say("err", e.message); } };

// ---------------------------------------------------------------- settings
let tab = "talk";
document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => loadTab(b.dataset.tab); });
function item(name, what, ...controls) {
  const row = el("div", "item"); row.appendChild(el("span", "name", name)); row.appendChild(el("span", "what", what));
  controls.forEach((c) => c && row.appendChild(c)); return row;
}
function button(label, onclick, cls) { const b = el("button", cls || "quiet", label); b.type = "button"; b.onclick = onclick; return b; }
function fail(box, e) { box.replaceChildren(el("div", "msg err", e.message)); }
async function act(box, call) { try { await call(); await loadTab(tab); } catch (e) { fail(box, e); } }

async function loadModels() {
  const box = $("modelRows");
  try {
    const m = await api("/api/models");
    box.replaceChildren(...m.rows.map((r) => {
      const where = r.where === "this computer" ? t("toThis") : r.where === "nowhere" ? t("toNowhere") : t("toCompany", { w: r.where });
      return item(r.spec, where + (r.note ? "; " + r.note : ""),
        r.current ? el("span", "tag good", t("current")) : r.usable ? button(t("use"), () => act(box, () => api("/api/model", { spec: r.spec }))) : null);
    }));
    $("modelNotes").replaceChildren(el("p", null, t("modelsHint")));
  } catch (e) { fail(box, e); }
  const lbox = $("localRows");
  if (!lbox.children.length) $("localBody").textContent = t("loading");
  try {
    const l = await api("/api/local");
    $("localBody").textContent = l.ollama ? t("localBodyOn", { g: l.memory_gb == null ? "?" : Math.round(l.memory_gb) }) : t("localBodyOff");
    lbox.replaceChildren(...l.rows.map((r) => {
      const fit = r.fit ? el("span", "tag " + (r.fit.startsWith("fits") ? "good" : r.fit.startsWith("tight") ? "warn" : "bad"), r.fit) : null;
      const get = r.pulled ? el("span", "tag good", t("downloaded")) : r.state === "gone" ? el("span", "tag bad", t("gone"))
        : l.ollama ? button(t("download"), () => act(lbox, () => api("/api/local/pull", { tag: r.tag }))) : null;
      return item(r.tag, r.family + ". " + t("size", { d: r.download_gb, n: r.need_gb }) + (r.note ? ". " + r.note : ""), fit, get);
    }));
  } catch (e) { fail(lbox, e); }
}
async function loadKeys() {
  const box = $("keyRows");
  try {
    const rows = await api("/api/keys");
    box.replaceChildren(...rows.map((r) => {
      const input = el("input"); input.type = "password"; input.placeholder = t("keyPh"); input.autocomplete = "off";
      input.setAttribute("aria-label", r.name);
      const state = el("span", "tag " + (r.saved ? "good" : ""), r.saved ? t("keySaved") : r.state.includes("environment") ? t("keyEnv") : t("keyNone"));
      const save = button(t("save"), () => { if (input.value.trim()) act(box, () => api("/api/keys", { provider: r.name, key: input.value })); });
      const row = el("div", "item"); row.appendChild(el("span", "name", r.name)); row.append(state, input, save);
      if (r.saved) row.appendChild(button(t("remove"), () => act(box, () => api("/api/keys/delete", { provider: r.name }))));
      return row;
    }));
  } catch (e) { fail(box, e); }
}
async function loadSpeech() {
  const box = $("speechRows");
  try {
    const s = await api("/api/speech");
    if (s.problem) { box.replaceChildren(el("div", "msg err", s.problem)); return; }
    box.replaceChildren(...s.rows.map((r) => item(r.spec, r.note + ". " + t("mb", { m: r.megabytes }),
      r.ready ? el("span", "tag good", t("ready")) : button(t("download"), () => act(box, () => api("/api/speech/install", { spec: r.spec }))))));
  } catch (e) { fail(box, e); }
}
async function loadTab(name) {
  tab = name;
  document.querySelectorAll("main > section").forEach((s) => s.classList.toggle("on", s.id === name));
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  if (name === "models") await loadModels();
  if (name === "keys") await loadKeys();
  if (name === "speech") await loadSpeech();
  if (name === "talk") $("ask").focus();
}
window.addEventListener("pagehide", () => { navigator.sendBeacon("/api/bye?t=" + encodeURIComponent(TOKEN)); });
paint(); poll(); setInterval(poll, 1000); $("ask").focus();
</script>
</body>
</html>
"""
