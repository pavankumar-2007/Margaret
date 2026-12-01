/* Margaret 2.0 front end */
const CFG = Object.assign({ FORM_URL: "", TASK_TIME_LIMIT_SECONDS: 600 }, window.VC_CONFIG || {});
const API = CFG.API_BASE != null ? CFG.API_BASE
  : (/^55\d\d$/.test(location.port) || location.protocol === "file:") ? "http://localhost:5000" : "";
const $ = (id) => document.getElementById(id);
const code = $("code"), gutter = $("gutter"), codeHighlight = $("codeHighlight");
const output = $("output"), errorOutput = $("errorOutput"), chat = $("chat");
const micBtn = $("micBtn"), textInput = $("textInput"), sendBtn = $("sendBtn"), statusEl = $("status");

/* ---------- tasks (the hidden tests live on the server) ---------- */
const TASKS = {
  t1: {
    title: "Wrong average",
    brief: "This program should print the average of the scores, but the answer is wrong. Find the bug and fix it.",
    starter: `def average(numbers):\n    total = 0\n    for n in numbers:\n        total += n\n    return total / len(numbers) + 1\n\nscores = [70, 80, 90]\nprint("Average:", average(scores))\n`,
  },
  t2: {
    title: "The crash",
    brief: "This program crashes. Find out why, then fix it so first_word returns the first word of any sentence.",
    starter: `def first_word(text):\n    words = text.split()\n    return words[1]\n\nprint(first_word("hello"))\n`,
  },
  t3: {
    title: "Counting vowels",
    brief: "This should count the vowels in a word, but it prints the wrong number. Find the bug and fix it.",
    starter: `def count_vowels(text):\n    count = 0\n    for ch in text.lower():\n        if ch in "aeiou":\n            count =+ 1\n    return count\n\nprint(count_vowels("education"))\n`,
  },
  t4: {
    title: "Add a feature",
    brief: "Add a function count_even(nums) that returns how many even numbers a list contains, then print count_even(numbers).",
    starter: `def is_even(n):\n    return n % 2 == 0\n\nnumbers = [1, 2, 3, 4, 5, 6]\nfor n in numbers:\n    print(n, is_even(n))\n\n# Write count_even below\n`,
  },
};
const SANDBOX = `def greet(name):\n    return "Hello, " + name\n\nprint(greet("world"))\n`;

const EXAMPLES = [
  {
    title: "Hello World",
    desc: "Simple greeting function to test running Python.",
    code: SANDBOX,
  },
  {
    title: "Average Calculator (with bug)",
    desc: "Practice finding and fixing an off-by-one arithmetic bug.",
    code: TASKS.t1.starter,
  },
  {
    title: "Fibonacci Sequence",
    desc: "Generate the first N Fibonacci numbers using a loop.",
    code: `def fibonacci(n):\n    a, b = 0, 1\n    result = []\n    for _ in range(n):\n        result.append(a)\n        a, b = b, a + b\n    return result\n\nprint(fibonacci(10))\n`,
  },
  {
    title: "Word Frequency Counter",
    desc: "Count how many times each word appears in a sentence.",
    code: `def word_counts(text):\n    counts = {}\n    for word in text.lower().split():\n        counts[word] = counts.get(word, 0) + 1\n    return counts\n\nsample = "Python is fun and Python is clear"\nprint(word_counts(sample))\n`,
  },
  {
    title: "ZeroDivisionError Example",
    desc: "Trigger a Python traceback to test error highlighting and AI help.",
    code: `def safe_divide(a, b):\n    return a / b\n\nprint(safe_divide(10, 0))\n`,
  },
];

/* ---------- state ---------- */
let mode = "voice", practice = true, participant = "", orderLabel = "", plan = [], step = 0;
let running = false, ended = false, busy = false;
let history = [], lastRun = null, pendingCode = null, lastUserPrompt = "";
let taskStart = 0, timerId = null, inputStart = null;
let listening = false, recognizer = null;
let errorLine = null, savedSnapshot = SANDBOX;
let ctr = freshCounters();

function freshCounters() {
  return { questions: 0, local_commands: 0, runs: 0, applied_fixes: 0, words: 0, input_seconds: 0, latency_ms: 0, roundtrip_ms: 0, recognition_errors: 0, corrections: 0, identified: 0, identified_seconds: 0 };
}
const canAct = () => practice || running;

/* ---------- toasts ---------- */
function showToast(message, kind = "") {
  const c = $("toastContainer");
  if (!c) return;
  const t = document.createElement("div");
  t.className = "toast" + (kind ? " " + kind : "");
  t.textContent = message;
  c.appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; setTimeout(() => t.remove(), 220); }, 2800);
}

/* ---------- syntax highlighting & markdown ---------- */
const escHtml = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const PY_KW = new Set(["False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try", "while", "with", "yield"]);
const PY_BI = new Set(["abs", "all", "any", "bool", "dict", "enumerate", "filter", "float", "input", "int", "isinstance", "len", "list", "map", "max", "min", "open", "print", "range", "round", "set", "sorted", "str", "sum", "tuple", "type", "zip"]);
const PY_TOKEN_RE = /(#[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_]\w*\b)/g;

function highlightPython(src) {
  let out = "", last = 0, m;
  PY_TOKEN_RE.lastIndex = 0;
  while ((m = PY_TOKEN_RE.exec(src)) !== null) {
    if (m.index > last) out += escHtml(src.slice(last, m.index));
    const tok = m[0];
    if (tok[0] === "#") out += `<span class="tok-cmt">${escHtml(tok)}</span>`;
    else if (tok[0] === '"' || tok[0] === "'") out += `<span class="tok-str">${escHtml(tok)}</span>`;
    else if (/^\d/.test(tok)) out += `<span class="tok-num">${escHtml(tok)}</span>`;
    else if (PY_KW.has(tok)) out += `<span class="tok-kw">${escHtml(tok)}</span>`;
    else if (PY_BI.has(tok)) out += `<span class="tok-bi">${escHtml(tok)}</span>`;
    else if (src[m.index + tok.length] === "(") out += `<span class="tok-fn">${escHtml(tok)}</span>`;
    else out += escHtml(tok);
    last = m.index + tok.length;
  }
  if (last < src.length) out += escHtml(src.slice(last));
  return out + (src.endsWith("\n") ? " " : "");
}

function renderMarkdown(text) {
  const parts = String(text || "").split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
  const frag = document.createElement("div");
  frag.className = "msg-body";
  for (let i = 0; i < parts.length; i += 3) {
    const prose = parts[i];
    if (prose) {
      const box = document.createElement("div");
      box.innerHTML = proseToHtml(prose);
      frag.appendChild(box);
    }
    if (i + 2 < parts.length) {
      const lang = (parts[i + 1] || "python").toLowerCase();
      const rawCode = parts[i + 2].replace(/\n$/, "");
      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";
      const head = document.createElement("div");
      head.className = "code-block-head";
      const lbl = document.createElement("span");
      lbl.textContent = lang || "code";
      const cp = document.createElement("button");
      cp.type = "button";
      cp.className = "mini-btn";
      cp.textContent = "Copy code";
      cp.addEventListener("click", () => copyText(rawCode, "Code copied"));
      head.append(lbl, cp);
      const pre = document.createElement("pre");
      pre.innerHTML = lang === "python" || lang === "py" ? highlightPython(rawCode) : escHtml(rawCode);
      wrap.append(head, pre);
      frag.appendChild(wrap);
    }
  }
  return frag;
}

function proseToHtml(prose) {
  return prose.split(/\n{2,}/).map((block) => {
    const b = block.trim();
    if (!b) return "";
    if (/^#{1,3}\s+/.test(b)) {
      const lvl = b.match(/^(#{1,3})/)[1].length;
      return `<h${lvl}>${inlineMd(b.replace(/^#{1,3}\s+/, ""))}</h${lvl}>`;
    }
    const lines = b.split("\n");
    if (lines.every((l) => /^\s*[-*]\s+/.test(l))) {
      return "<ul>" + lines.map((l) => `<li>${inlineMd(l.replace(/^\s*[-*]\s+/, ""))}</li>`).join("") + "</ul>";
    }
    if (lines.every((l) => /^\s*\d+\.\s+/.test(l))) {
      return "<ol>" + lines.map((l) => `<li>${inlineMd(l.replace(/^\s*\d+\.\s+/, ""))}</li>`).join("") + "</ol>";
    }
    return `<p>${lines.map(inlineMd).join("<br>")}</p>`;
  }).join("");
}

function inlineMd(s) {
  return escHtml(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
}

async function copyText(txt, okMsg = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(txt);
    showToast(okMsg, "ok");
  } catch {
    showToast("Could not access clipboard.", "err");
  }
}

/* ---------- editor ---------- */
function currentLine() { return code.value.slice(0, code.selectionStart).split("\n").length; }
function updateDirty() {
  const dirty = code.value !== savedSnapshot;
  const b = $("dirtyBadge");
  if (!b) return;
  b.textContent = dirty ? "Unsaved" : "Saved";
  b.classList.toggle("unsaved", dirty);
}
function renderGutter() {
  const total = code.value.split("\n").length, cur = currentLine();
  gutter.innerHTML = Array.from({ length: total }, (_, i) => {
    const ln = i + 1;
    const cls = [ln === cur ? "cur" : "", ln === errorLine ? "errline" : ""].filter(Boolean).join(" ");
    return cls ? `<span class="${cls}">${ln}</span>` : ln;
  }).join("\n");
  if (codeHighlight) codeHighlight.innerHTML = highlightPython(code.value);
  syncEditorScroll();
  $("cursorInfo").textContent = `line ${cur} of ${total}`;
  updateBracketInfo();
  updateDirty();
  scheduleAutoSave();
}
function updateBracketInfo() {
  const bi = $("bracketInfo");
  if (!bi) return;
  const pos = code.selectionStart, ch = code.value[pos] || code.value[pos - 1];
  const pairs = { "(": ")", "[": "]", "{": "}", ")": "(", "]": "[", "}": "{" };
  if (!pairs[ch]) { bi.textContent = ""; return; }
  const open = "([{".includes(ch);
  const idx = code.value[pos] === ch ? pos : pos - 1;
  let depth = 0, matched = false;
  for (let i = idx; open ? i < code.value.length : i >= 0; open ? i++ : i--) {
    const c = code.value[i];
    if (c === ch) depth++;
    else if (c === pairs[ch]) { depth--; if (depth === 0) { matched = true; break; } }
  }
  bi.textContent = matched ? `${ch}${pairs[ch]} matched` : `unmatched ${ch}`;
  bi.style.color = matched ? "var(--ok)" : "var(--err)";
}
let autoSaveTimer = null;
function scheduleAutoSave() {
  if (!practice) return;
  clearTimeout(autoSaveTimer);
  autoSaveTimer = setTimeout(() => {
    try { localStorage.setItem("margret_workspace", code.value); savedSnapshot = code.value; updateDirty(); } catch {}
  }, 1000);
}
window.addEventListener("beforeunload", (e) => {
  if (practice && code.value !== savedSnapshot) { e.preventDefault(); e.returnValue = ""; }
});
function syncEditorScroll() {
  gutter.scrollTop = code.scrollTop;
  if (codeHighlight) {
    codeHighlight.scrollTop = code.scrollTop;
    codeHighlight.scrollLeft = code.scrollLeft;
  }
}
function gotoLine(n) {
  const lines = code.value.split("\n");
  n = Math.max(1, Math.min(n, lines.length));
  const start = lines.slice(0, n - 1).join("\n").length + (n > 1 ? 1 : 0);
  code.focus();
  code.setSelectionRange(start, start + lines[n - 1].length);
  code.scrollTop = Math.max(0, (n - 4) * 21);
  renderGutter();
  return lines[n - 1];
}
function insertText(t) {
  code.focus();
  if (!document.execCommand("insertText", false, t)) {
    code.setRangeText(t, code.selectionStart, code.selectionEnd, "end");
    code.dispatchEvent(new Event("input"));
  }
}
code.addEventListener("keydown", (e) => {
  if (e.key === "Tab") {
    e.preventDefault();
    if (e.shiftKey) {
      const start = code.selectionStart;
      const lineStart = code.value.lastIndexOf("\n", start - 1) + 1;
      if (code.value.slice(lineStart, lineStart + 4) === "    ") {
        code.setSelectionRange(lineStart, lineStart + 4);
        insertText("");
      }
    } else {
      insertText("    ");
    }
  } else if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && !code.readOnly) {
    e.preventDefault();
    const before = code.value.slice(0, code.selectionStart);
    const line = before.slice(before.lastIndexOf("\n") + 1);
    let indent = line.match(/^\s*/)[0];
    if (/:\s*$/.test(line)) indent += "    ";
    insertText("\n" + indent);
  } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    runCode();
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
    e.preventDefault();
    $("findBar").classList.remove("hidden");
    $("findInput").focus();
  }
});
$("undoBtn").addEventListener("click", () => { code.focus(); document.execCommand("undo"); renderGutter(); });
$("redoBtn").addEventListener("click", () => { code.focus(); document.execCommand("redo"); renderGutter(); });
$("findBtn").addEventListener("click", () => { $("findBar").classList.toggle("hidden"); if (!$("findBar").classList.contains("hidden")) $("findInput").focus(); });
$("findCloseBtn").addEventListener("click", () => $("findBar").classList.add("hidden"));
$("findInput").addEventListener("keydown", (e) => { if (e.key === "Escape") $("findBar").classList.add("hidden"); if (e.key === "Enter") $("findNextBtn").click(); });
$("findNextBtn").addEventListener("click", () => {
  const q = $("findInput").value;
  if (!q) return;
  const from = code.selectionEnd;
  let idx = code.value.indexOf(q, from);
  if (idx === -1) idx = code.value.indexOf(q, 0);
  if (idx === -1) return showToast(`"${q}" not found`);
  code.focus();
  code.setSelectionRange(idx, idx + q.length);
  renderGutter();
});
$("replaceOneBtn").addEventListener("click", () => {
  const q = $("findInput").value, rep = $("replaceInput").value;
  if (!q) return;
  if (code.value.slice(code.selectionStart, code.selectionEnd) === q) {
    insertText(rep);
  }
  $("findNextBtn").click();
});
$("replaceAllBtn").addEventListener("click", () => {
  const q = $("findInput").value, rep = $("replaceInput").value;
  if (!q) return;
  const count = code.value.split(q).length - 1;
  if (!count) return showToast(`"${q}" not found`);
  code.value = code.value.split(q).join(rep);
  renderGutter();
  showToast(`Replaced ${count} occurrence(s)`, "ok");
});
$("fullscreenEditorBtn").addEventListener("click", () => {
  const ws = $("workspace");
  const full = ws.classList.toggle("editor-fullscreen");
  $("fullscreenEditorBtn").textContent = full ? "Exit Fullscreen" : "Fullscreen";
});
["input", "click", "keyup"].forEach((ev) => code.addEventListener(ev, renderGutter));
code.addEventListener("scroll", syncEditorScroll);

function saveWorkspace() {
  if (!practice) return;
  try {
    localStorage.setItem("margret_workspace", code.value);
    savedSnapshot = code.value;
    updateDirty();
    showToast("Workspace saved", "ok");
  } catch {
    showToast("Could not save to browser storage", "err");
  }
}
function downloadCode() {
  const blob = new Blob([code.value], { type: "text/x-python" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "main.py";
  a.click();
  URL.revokeObjectURL(a.href);
  showToast("Downloaded main.py", "ok");
}
function clearEditor() {
  if (!canAct()) return;
  if (code.value.trim() && !confirm("Clear the editor contents?")) return;
  code.value = "";
  errorLine = null;
  renderGutter();
}
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    saveWorkspace();
  }
});

/* ---------- resizable panels ---------- */
(function initResizer() {
  const resizer = $("resizer"), editorPane = document.querySelector(".editor-pane"), chatPane = document.querySelector(".chat-pane");
  if (!resizer || !editorPane || !chatPane) return;
  let dragging = false;
  resizer.addEventListener("mousedown", () => { dragging = true; resizer.classList.add("dragging"); document.body.style.userSelect = "none"; });
  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const total = $("workspace").clientWidth;
    const pct = Math.max(25, Math.min(75, (e.clientX / total) * 100));
    editorPane.style.flex = `0 0 ${pct}%`;
    chatPane.style.flex = `1 1 ${100 - pct}%`;
  });
  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false; resizer.classList.remove("dragging"); document.body.style.userSelect = "";
  });
})();

/* ---------- mobile tabs ---------- */
document.querySelectorAll("#mobileTabs .tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#mobileTabs .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
    const pane = btn.dataset.pane;
    const ep = document.querySelector(".editor-pane"), cp = document.querySelector(".chat-pane");
    ep.classList.toggle("mobile-active", pane === "editor" || pane === "output");
    ep.classList.toggle("mobile-output", pane === "output");
    cp.classList.toggle("mobile-active", pane === "chat");
  });
});
document.querySelector(".editor-pane").classList.add("mobile-active");

/* ---------- logging ---------- */
function log(type, extra = {}) {
  const t = !practice && plan[step];
  const base = {
    type, participant: participant || "practice", mode,
    provider: cfg ? cfg.provider : "", model: activeModel(),
    task: t ? t.task : "practice", round: t ? t.round : 0, step: t ? step + 1 : 0, order: orderLabel,
  };
  fetch(API + "/api/log", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...base, ...extra }) }).catch(() => {});
}

/* ---------- chat ui ---------- */
function toggleChatEmpty() {
  const empty = $("chatEmpty");
  if (!empty) return;
  const hasMsgs = chat.querySelectorAll(".msg").length > 0;
  empty.classList.toggle("hidden", hasMsgs);
}
function addMsg(role, text, note, opts = {}) {
  const d = document.createElement("div");
  d.className = "msg " + role + (opts.thinking ? " thinking-msg" : "");
  if (opts.thinking) {
    d.innerHTML = `<span class="spinner"></span><span>${escHtml(text)}</span>`;
  } else if (role === "ai") {
    d.appendChild(renderMarkdown(text));
    const foot = document.createElement("div");
    foot.className = "msg-footer";
    const sm = document.createElement("small");
    sm.textContent = note || "";
    const actions = document.createElement("div");
    actions.className = "msg-actions";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button"; copyBtn.className = "mini-btn"; copyBtn.textContent = "Copy";
    copyBtn.addEventListener("click", () => copyText(text, "Response copied"));
    actions.appendChild(copyBtn);
    if (opts.canRegenerate && lastUserPrompt) {
      const regenBtn = document.createElement("button");
      regenBtn.type = "button"; regenBtn.className = "mini-btn"; regenBtn.textContent = "Regenerate";
      regenBtn.addEventListener("click", () => regenerateLast());
      actions.appendChild(regenBtn);
    }
    foot.append(sm, actions);
    d.appendChild(foot);
  } else {
    d.textContent = text;
    if (note) { const s = document.createElement("small"); s.textContent = note; d.appendChild(s); }
  }
  chat.appendChild(d);
  toggleChatEmpty();
  chat.scrollTop = chat.scrollHeight;
  return d;
}
function setStatus(s) {
  statusEl.textContent = s;
  statusEl.className = "status-pill" + (s !== "idle" ? " " + s : "");
  const stopBtn = $("stopSpeakBtn");
  if (stopBtn) stopBtn.classList.toggle("hidden", s !== "speaking");
}

/* ---------- speech out ---------- */
let voiceRate = parseFloat(localStorage.getItem("margret_voice_rate") || "1.05");
let selectedVoiceURI = localStorage.getItem("margret_voice_uri") || "";
function populateVoices() {
  const sel = $("voiceSelect");
  if (!sel || !("speechSynthesis" in window)) return;
  const voices = speechSynthesis.getVoices().filter((v) => v.lang.startsWith("en"));
  sel.innerHTML = `<option value="">Default voice</option>` + voices.map((v) =>
    `<option value="${escHtml(v.voiceURI)}"${v.voiceURI === selectedVoiceURI ? " selected" : ""}>${escHtml(v.name)}</option>`
  ).join("");
}
if ("speechSynthesis" in window) {
  populateVoices();
  speechSynthesis.onvoiceschanged = populateVoices;
}
if ($("voiceSelect")) {
  $("voiceSelect").addEventListener("change", (e) => {
    selectedVoiceURI = e.target.value;
    try { localStorage.setItem("margret_voice_uri", selectedVoiceURI); } catch {}
  });
}
if ($("voiceRate")) {
  $("voiceRate").value = String(voiceRate);
  $("voiceRateLabel").textContent = `${voiceRate.toFixed(1)}x`;
  $("voiceRate").addEventListener("input", (e) => {
    voiceRate = parseFloat(e.target.value);
    $("voiceRateLabel").textContent = `${voiceRate.toFixed(1)}x`;
    try { localStorage.setItem("margret_voice_rate", String(voiceRate)); } catch {}
  });
}

function speak(text) {
  if (mode !== "voice" || !text || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.rate = voiceRate;
  if (selectedVoiceURI) {
    const v = speechSynthesis.getVoices().find((x) => x.voiceURI === selectedVoiceURI);
    if (v) u.voice = v;
  }
  u.onstart = () => setStatus("speaking");
  u.onend = () => setStatus("idle");
  u.onerror = () => setStatus("idle");
  speechSynthesis.speak(u);
}
function hush() {
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  if (statusEl.textContent === "speaking") setStatus("idle");
}
$("stopSpeakBtn").addEventListener("click", hush);

/* ---------- speech in ---------- */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
function setupRecognizer() {
  if (!SR) { addMsg("sys", "This browser has no speech recognition. Use Chrome or Edge for voice mode."); return; }
  recognizer = new SR();
  recognizer.lang = "en-US";
  recognizer.interimResults = true;
  recognizer.continuous = false;
  recognizer.onstart = () => {
    listening = true;
    micBtn.classList.add("listening");
    setStatus("listening");
    $("voicePreview").classList.remove("hidden");
    $("voicePreviewText").textContent = "Listening...";
    hush();
    inputStart = Date.now();
  };
  recognizer.onend = () => {
    listening = false;
    micBtn.classList.remove("listening");
    $("voicePreview").classList.add("hidden");
    if (statusEl.textContent === "listening") setStatus("idle");
  };
  recognizer.onerror = (e) => {
    if (e.error === "aborted") return;
    ctr.recognition_errors++;
    log("recognition_error", { error: e.error });
    const hints = { "not-allowed": "Microphone blocked. Allow the mic in the browser address bar.", "no-speech": "I did not hear anything. Click the mic and try again.", network: "Speech recognition needs an internet connection.", "audio-capture": "No microphone found." };
    addMsg("sys", hints[e.error] || `Mic problem: ${e.error}`);
  };
  recognizer.onresult = (e) => {
    let text = "", final = false;
    for (const r of e.results) { text += r[0].transcript; final = final || r.isFinal; }
    textInput.value = text;
    $("voicePreviewText").textContent = text || "Listening...";
    if (final) {
      textInput.value = "";
      $("voicePreview").classList.add("hidden");
      submit(text.trim());
    }
  };
}
function toggleMic() {
  if (micBtn.disabled) return;
  if (practice && mode !== "voice") setMode("voice");
  if (!recognizer) { addMsg("sys", "Speech recognition is not available in this browser."); return; }
  try { listening ? recognizer.stop() : recognizer.start(); } catch { /* already started */ }
}
micBtn.addEventListener("click", toggleMic);
document.addEventListener("keydown", (e) => { if (e.altKey && e.key.toLowerCase() === "m") { e.preventDefault(); toggleMic(); } });

/* ---------- local voice commands (navigation) ---------- */
const NUMS = { zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20 };
const toNum = (s) => (/^\d+$/.test(s) ? +s : NUMS[s.toLowerCase()]);
function defs() {
  return code.value.split("\n").map((l, i) => {
    const m = l.match(/^\s*(?:async\s+)?(?:def|class)\s+(\w+)/);
    return m ? { name: m[1], line: i + 1 } : null;
  }).filter(Boolean);
}
function findDef(spoken) {
  const want = spoken.toLowerCase().replace(/\s+/g, "_");
  const flat = (s) => s.toLowerCase().replace(/_/g, "");
  return defs().find((d) => d.name.toLowerCase() === want || flat(d.name) === flat(want)) || null;
}
const say = (line, text) => `Line ${line}: ${text.trim() || "blank line"}`;

function handleLocal(text) {
  const t = text.toLowerCase().replace(/[.?!,]+$/g, "").trim();
  const total = code.value.split("\n").length, cur = currentLine();
  let m;
  if ((m = t.match(/^(?:go to|jump to|show me|open) line(?: number)? (\w+)$/)) && toNum(m[1]) !== undefined) {
    const n = Math.max(1, Math.min(toNum(m[1]), total));
    return say(n, gotoLine(n));
  }
  if ((m = t.match(/^(?:go to|jump to|find|show me|open) (?:the )?(?:function|class|method) (.+)$/))) {
    const d = findDef(m[1]);
    return d ? (gotoLine(d.line), `${d.name} starts on line ${d.line}.`) : `I could not find a function called ${m[1]}.`;
  }
  if (/^(next line|go down|down)$/.test(t)) return say(Math.min(cur + 1, total), gotoLine(Math.min(cur + 1, total)));
  if (/^(previous line|last line up|go up|up)$/.test(t)) return say(Math.max(cur - 1, 1), gotoLine(Math.max(cur - 1, 1)));
  if (/^(go to the top|top|go to the start|first line)$/.test(t)) return say(1, gotoLine(1));
  if (/^(go to the bottom|bottom|go to the end|last line)$/.test(t)) return say(total, gotoLine(total));
  if (/^(list the functions|list functions|what functions are there|show functions)$/.test(t)) {
    const d = defs();
    return d.length ? "Functions: " + d.map((x) => `${x.name} on line ${x.line}`).join(", ") + "." : "There are no functions yet.";
  }
  if (/^(run|run it|run the code|run the program|execute)$/.test(t)) { runCode(); return "Running it."; }
  if (/^(read|read this line|read the line|read line)$/.test(t)) return say(cur, gotoLine(cur));
  if (/^(what line am i on|which line)$/.test(t)) return `You are on line ${cur} of ${total}.`;
  if (/^how many lines/.test(t)) return `The file has ${total} lines.`;
  if (/^(stop|be quiet|stop talking|quiet)$/.test(t)) { hush(); return ""; }
  return null;
}

/* ---------- run and check ---------- */
function renderTraceback(errText) {
  errorLine = null;
  if (!errText) {
    errorOutput.textContent = "";
    errorOutput.classList.add("hidden");
    renderGutter();
    return;
  }
  const m = errText.match(/File "main\.py", line (\d+)/);
  if (m) errorLine = Number(m[1]);
  errorOutput.innerHTML = escHtml(errText).replace(/File "main\.py", line (\d+)/g, (_, ln) =>
    `File "main.py", <span class="tb-line-link" data-line="${ln}">line ${ln}</span>`
  );
  errorOutput.querySelectorAll(".tb-line-link").forEach((el) => {
    el.addEventListener("click", () => gotoLine(Number(el.dataset.line)));
  });
  errorOutput.classList.remove("hidden");
  renderGutter();
}

async function runCode() {
  if (!canAct()) return;
  const badge = $("execBadge"), timeEl = $("execTime");
  badge.textContent = "Running"; badge.className = "exec-badge running";
  timeEl.textContent = "";
  output.textContent = "Running...";
  output.className = "output";
  errorOutput.classList.add("hidden");
  try {
    const r = await fetch(API + "/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: code.value }) });
    lastRun = await r.json();
  } catch {
    badge.textContent = "Offline"; badge.className = "exec-badge err";
    output.textContent = "Cannot reach the backend. Start it with start.bat (or: python app.py).";
    output.className = "output err";
    return;
  }
  const ok = lastRun.status === "ok";
  badge.textContent = lastRun.code === "execution_disabled" ? "Disabled" : (ok ? "Success" : "Error");
  badge.className = "exec-badge " + (ok ? "ok" : "err");
  if (lastRun.code === "execution_disabled") showToast("Server-side Python execution is disabled in public mode.", "err");
  if (lastRun.duration_ms != null) timeEl.textContent = `${lastRun.duration_ms} ms`;

  const stdout = lastRun.stdout != null ? lastRun.stdout : (ok ? lastRun.output : "");
  const stderr = lastRun.stderr != null ? lastRun.stderr : (!ok ? lastRun.output : "");
  output.textContent = stdout || (stderr ? "" : "(no output)");
  output.className = "output " + (ok ? "ok" : "err");
  renderTraceback(stderr);

  ctr.runs++;
  log("run", { status: lastRun.status });
  if (!ok && mode === "voice" && !practice) speak("That run hit an error. Ask me what went wrong.");
  if (!practice && running) checkSolved();
}
async function checkSolved() {
  try {
    const r = await fetch(API + "/api/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ task: plan[step].task, code: code.value }) });
    if ((await r.json()).passed) endTask("solved");
  } catch { /* ignore */ }
}
$("runBtn").addEventListener("click", runCode);
$("copyOutputBtn").addEventListener("click", () => {
  const txt = [output.textContent, errorOutput.classList.contains("hidden") ? "" : errorOutput.textContent].filter(Boolean).join("\n\n");
  copyText(txt, "Output copied");
});
$("clearOutputBtn").addEventListener("click", () => {
  output.textContent = "Run the code to see output here.";
  output.className = "output";
  renderTraceback("");
  $("execBadge").textContent = "Idle";
  $("execBadge").className = "exec-badge";
  $("execTime").textContent = "";
});

/* ---------- submit a message ---------- */
const CORRECTION = /^(no|nope|not that|i meant|actually|wrong|that's not|that is not|i said)\b/i;

let chatAbort = null;
$("stopGenBtn").addEventListener("click", () => { if (chatAbort) chatAbort.abort(); });

async function submit(raw, opts = {}) {
  const text = (raw || "").trim();
  if (!text || !canAct()) return;
  const inputSeconds = inputStart ? (Date.now() - inputStart) / 1000 : 0;
  inputStart = null;
  const words = text.split(/\s+/).length;
  const t = text.toLowerCase().replace(/[.!?,]+$/g, "").trim();
  if (!opts.skipUserEcho) {
    addMsg("user", text);
    lastUserPrompt = text;
  }
  ctr.words += words;
  ctr.input_seconds += inputSeconds;

  if (pendingCode != null) {
    if (/^(apply|apply it|yes|do it|accept|apply the change)$/.test(t)) return applyProposal();
    if (/^(reject|reject it|no|cancel|discard)$/.test(t)) return rejectProposal();
  }

  const local = handleLocal(text);
  if (local !== null) {
    ctr.local_commands++;
    if (local) { addMsg("ai", local, "handled locally"); speak(local); }
    log("local_command", { words, input_seconds: round1(inputSeconds) });
    return;
  }

  if (busy) { addMsg("sys", "Still thinking about the last question."); return; }
  busy = true;
  setStatus("thinking");
  $("stopGenBtn").classList.remove("hidden");
  chatAbort = new AbortController();
  const thinking = addMsg("sys", "Margaret is thinking...", null, { thinking: true });
  let data;
  const rt0 = performance.now();
  try {
    const r = await fetch(API + "/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: chatAbort.signal,
      body: JSON.stringify({ message: text, code: code.value, cursor_line: currentLine(), last_run: lastRun, history }),
    });
    const raw2 = await r.text();
    try { data = JSON.parse(raw2); } catch { throw new Error("The backend did not answer. Is it running?"); }
    if (!r.ok) {
      if (data.code === "billing" && practice) setCfgMsg(data.error || "Billing configuration required.", false);
      throw new Error(data.error || "request failed");
    }
  } catch (err) {
    thinking.remove(); toggleChatEmpty(); busy = false; setStatus("idle"); $("stopGenBtn").classList.add("hidden"); chatAbort = null;
    if (err.name === "AbortError") { addMsg("sys", "Response generation stopped."); return; }
    const msg = String(err.message || err);
    log("ai_error", { error: msg.slice(0, 160) });
    addMsg("sys", /Failed to fetch|NetworkError/i.test(msg) ? "Cannot reach the backend. Start it with start.bat (or: python app.py)." : msg);
    return;
  }
  thinking.remove(); busy = false; setStatus("idle"); $("stopGenBtn").classList.add("hidden"); chatAbort = null;

  const roundtrip = Math.round(performance.now() - rt0);
  ctr.questions++;
  ctr.latency_ms += data.latency_ms || 0;
  ctr.roundtrip_ms += roundtrip;
  const corr = CORRECTION.test(text);
  if (corr) ctr.corrections++;
  log("ask", { words, input_seconds: round1(inputSeconds), latency_ms: data.latency_ms, roundtrip_ms: roundtrip, was_correction: corr, provider: data.provider, model: data.model });
  if (!cfg || cfg.provider !== data.provider || activeModel() !== data.model) loadConfig();

  history.push({ role: "user", content: text }, { role: "assistant", content: data.speech || "(no reply)" });
  const bodyText = data.explanation ? `${data.speech}\n\n${data.explanation}` : data.speech;
  addMsg("ai", bodyText, `${data.label || data.provider} · ${data.model} · ${data.latency_ms} ms`, { canRegenerate: true });
  speak(data.speech);
  if (data.goto_line) gotoLine(Number(data.goto_line));
  if (typeof data.new_code === "string" && data.new_code.trim() && data.new_code.trim() !== code.value.trim()) showProposal(data.new_code);
}
function regenerateLast() {
  if (busy || !lastUserPrompt) return;
  if (history.length >= 2 && history[history.length - 1].role === "assistant") history.splice(-2, 2);
  submit(lastUserPrompt, { skipUserEcho: true });
}
const round1 = (x) => Math.round(x * 10) / 10;

document.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => submit(c.dataset.prompt)));
$("clearChatBtn").addEventListener("click", () => {
  history = [];
  lastUserPrompt = "";
  chat.querySelectorAll(".msg").forEach((el) => el.remove());
  toggleChatEmpty();
  showToast("Conversation cleared");
});

/* ---------- proposal / diff ---------- */
function lineDiff(a, b) {
  const A = a.split("\n"), B = b.split("\n");
  const dp = Array.from({ length: A.length + 1 }, () => new Array(B.length + 1).fill(0));
  for (let i = A.length - 1; i >= 0; i--)
    for (let j = B.length - 1; j >= 0; j--)
      dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < A.length && j < B.length) {
    if (A[i] === B[j]) { out.push(["", A[i]]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) out.push(["del", A[i++]]);
    else out.push(["add", B[j++]]);
  }
  while (i < A.length) out.push(["del", A[i++]]);
  while (j < B.length) out.push(["add", B[j++]]);
  return out;
}
function showProposal(newCode) {
  pendingCode = newCode;
  const d = $("diff");
  d.innerHTML = "";
  lineDiff(code.value, newCode).forEach(([k, line]) => {
    const s = document.createElement("div");
    s.className = k;
    s.textContent = (k === "add" ? "+ " : k === "del" ? "- " : "  ") + line;
    d.appendChild(s);
  });
  $("proposal").classList.remove("hidden");
  speak("I have a change ready. Say apply, or reject.");
}
function applyProposal() {
  if (pendingCode == null) return;
  code.value = pendingCode;
  pendingCode = null;
  $("proposal").classList.add("hidden");
  renderGutter();
  ctr.applied_fixes++;
  log("fix_applied");
  addMsg("sys", "Change applied. Running it...");
  runCode();
}
function rejectProposal() { pendingCode = null; $("proposal").classList.add("hidden"); addMsg("sys", "Change rejected."); }
$("applyBtn").addEventListener("click", () => canAct() && applyProposal());
$("rejectBtn").addEventListener("click", rejectProposal);

/* ---------- typed input ---------- */
function sendTyped() {
  const v = textInput.value.trim();
  if (!v) return;
  textInput.value = "";
  submit(v);
}
sendBtn.addEventListener("click", sendTyped);
textInput.addEventListener("keydown", (e) => { if (e.key === "Enter") sendTyped(); });
textInput.addEventListener("input", () => { if (!listening && inputStart === null) inputStart = Date.now(); });

/* ---------- mode and ui state ---------- */
function setMode(m) {
  mode = m;
  if (m === "text") { hush(); if (listening && recognizer) recognizer.stop(); }
  applyUI();
  if (practice) addMsg("sys", `Switched to ${m} mode.`);
}
document.querySelectorAll("#modeToggle button").forEach((b) => b.addEventListener("click", () => practice && setMode(b.dataset.mode)));

function applyUI() {
  const act = canAct(), lockVoice = !practice && mode === "voice", lockText = !practice && mode === "text";
  document.querySelectorAll("#modeToggle button").forEach((b) => { b.classList.toggle("active", b.dataset.mode === mode); b.disabled = !practice; });
  textInput.disabled = !act || lockVoice;
  sendBtn.disabled = !act || lockVoice;
  micBtn.disabled = !act || lockText;
  code.readOnly = !act;
  $("runBtn").disabled = !act;
  textInput.placeholder = lockVoice ? "Voice round: use the microphone (Alt+M)" : "Type a question or a command...";
  renderLock();
}

/* ---------- study flow ---------- */
function makePlan(id) {
  const m = id.match(/\d+/);
  const n = m ? parseInt(m[0], 10) : [...id].reduce((a, c) => a + c.charCodeAt(0), 0);
  const first = n % 2 === 1 ? "voice" : "text", second = first === "voice" ? "text" : "voice";
  orderLabel = first + "-first";
  return [
    { round: 1, mode: first, task: "t1" }, { round: 1, mode: first, task: "t2" },
    { round: 2, mode: second, task: "t3" }, { round: 2, mode: second, task: "t4" },
  ];
}
function saveSession() {
  try { practice ? localStorage.removeItem("vc_session") : localStorage.setItem("vc_session", JSON.stringify({ participant, step })); } catch { /* storage blocked */ }
}
function readSession() { try { return JSON.parse(localStorage.getItem("vc_session") || "null"); } catch { return null; } }
function clearSession() { try { localStorage.removeItem("vc_session"); } catch { /* ignore */ } }

function resetWorkspace(text) {
  history = []; lastRun = null; pendingCode = null; lastUserPrompt = ""; errorLine = null; ctr = freshCounters(); busy = false; inputStart = null;
  $("proposal").classList.add("hidden");
  code.value = text;
  savedSnapshot = text;
  output.textContent = "Run the code to see output here.";
  output.className = "output";
  renderTraceback("");
  $("execBadge").textContent = "Idle";
  $("execBadge").className = "exec-badge";
  $("execTime").textContent = "";
  chat.querySelectorAll(".msg").forEach((el) => el.remove());
  toggleChatEmpty();
  hush();
  renderGutter();
}

function startPractice(initialCode) {
  practice = true; participant = "practice"; orderLabel = ""; plan = []; running = false; ended = false;
  clearInterval(timerId);
  $("taskbar").classList.add("hidden");
  const saved = initialCode !== undefined ? initialCode : (localStorage.getItem("margret_workspace") || SANDBOX);
  resetWorkspace(saved);
  clearSession();
  applyUI();
  addMsg("sys", "Hi, I'm Margaret. This is practice mode, so nothing here is counted in the study. Try the mic, switch modes, and ask me about the code.");
}
function startStudy(id, atStep) {
  practice = false; participant = id; plan = makePlan(id); step = atStep;
  $("taskbar").classList.remove("hidden");
  loadStep();
  log("session_start");
  if (lastStatus && !lastStatus.configured) addMsg("sys", `Warning: ${lastStatus.label} is not ready (${lastStatus.message}). Press Session, choose Practice and fix it in the AI provider bar before running participants.`);
}
function loadStep() {
  const s = plan[step], t = TASKS[s.task];
  mode = s.mode; running = false; ended = false;
  clearInterval(timerId);
  resetWorkspace(t.starter);
  const bar = $("taskbar");
  bar.classList.remove("solved");
  $("tbInfo").textContent = `Participant ${participant} · Round ${s.round} of 2 · ${mode.toUpperCase()} mode · Task ${step + 1} of 4`;
  $("tbTitle").textContent = t.title;
  $("tbBrief").textContent = t.brief;
  $("timer").textContent = "0:00";
  $("startTaskBtn").classList.remove("hidden");
  $("skipBtn").classList.add("hidden");
  $("foundBtn").classList.add("hidden");
  $("nextBtn").classList.add("hidden");
  addMsg("sys", "Read the task above, then press Start task. The timer begins when you do.");
  applyUI();
  saveSession();
  if (step === 0 || step === 2) showRoundDialog(s);
}
function showRoundDialog(s) {
  const voice = s.mode === "voice";
  $("roundTitle").textContent = `Round ${s.round}: ${voice ? "voice" : "text"} only`;
  $("roundText").textContent = voice
    ? "In this round talk to the assistant. Click the microphone (or press Alt+M), speak, and the answer is read aloud. Try \"why did it fail?\", \"fix it\", \"go to line 3\" or \"run the code\". Say \"apply\" to accept a proposed change. The chat typing box is switched off, but you can still edit the code in the editor with the keyboard. Press Start task when you are ready: the editor and the assistant unlock and the timer begins."
    : "In this round type to the assistant in the chat box. The microphone is switched off and answers are shown on screen only. You can also edit the code directly in the editor. Press Start task when you are ready: the editor and the chat box unlock and the timer begins.";
  $("roundDialog").showModal();
}
$("roundOk").addEventListener("click", () => $("roundDialog").close());

function startTask() {
  running = true;
  taskStart = Date.now();
  clearInterval(timerId);
  timerId = setInterval(tick, 500);
  $("startTaskBtn").classList.add("hidden");
  $("skipBtn").classList.remove("hidden");
  const found = $("foundBtn");
  found.textContent = plan[step].task === "t4" ? "I know what to write" : "I found the problem";
  found.disabled = false;
  found.classList.remove("hidden");
  applyUI();
  log("task_start");
  if (mode === "voice") speak("Hi, I'm Margaret. Click the microphone and ask me anything about the code.");
  if (mode === "text") textInput.focus(); else code.focus();
}
function tick() {
  const s = Math.floor((Date.now() - taskStart) / 1000);
  $("timer").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  if (s >= CFG.TASK_TIME_LIMIT_SECONDS) { addMsg("sys", "Time is up for this task."); endTask("timeout"); }
}
function endTask(reason) {
  if (!running) return;
  running = false; ended = true;
  clearInterval(timerId);
  const seconds = round1((Date.now() - taskStart) / 1000);
  log("task_end", { completed: reason === "solved", ended: reason, seconds, ...ctr, input_seconds: round1(ctr.input_seconds) });
  if (listening && recognizer) recognizer.stop();
  $("skipBtn").classList.add("hidden");
  $("foundBtn").classList.add("hidden");
  $("nextBtn").textContent = step >= plan.length - 1 ? "Finish" : "Next task";
  $("nextBtn").classList.remove("hidden");
  if (reason === "solved") {
    $("taskbar").classList.add("solved");
    $("tbInfo").textContent += `  ✓ solved in ${seconds} s`;
    addMsg("sys good", `All checks passed. Solved in ${seconds} seconds.`);
    speak("All checks passed. Well done.");
  }
  applyUI();
}
$("startTaskBtn").addEventListener("click", startTask);
$("foundBtn").addEventListener("click", () => {
  if (!running || ctr.identified) return;
  ctr.identified = 1;
  ctr.identified_seconds = round1((Date.now() - taskStart) / 1000);
  $("foundBtn").disabled = true;
  log("identified", { identified_seconds: ctr.identified_seconds });
  addMsg("sys", `Noted at ${ctr.identified_seconds} s. Now fix it.`);
});
$("skipBtn").addEventListener("click", () => { if (confirm("Skip this task? It will be recorded as not solved.")) endTask("skipped"); });
$("nextBtn").addEventListener("click", () => {
  if (step >= plan.length - 1) return finishStudy();
  step++;
  loadStep();
});
function finishStudy() {
  clearSession();
  $("taskbar").classList.add("hidden");
  startPractice(SANDBOX);
  const has = !!CFG.FORM_URL;
  $("formLink").classList.toggle("hidden", !has);
  $("noForm").classList.toggle("hidden", has);
  if (has) $("formLink").href = CFG.FORM_URL;
  $("finishDialog").showModal();
}
$("finishNext").addEventListener("click", () => { $("finishDialog").close(); openSetup(); });
$("finishClose").addEventListener("click", () => $("finishDialog").close());

/* ---------- workspace nav, examples, shortcuts, welcome ---------- */
$("newWorkspaceBtn").addEventListener("click", () => {
  if (!practice) return showToast("Finish or leave the study session first", "err");
  if (code.value !== savedSnapshot && !confirm("Start a new workspace? Unsaved changes will be lost.")) return;
  localStorage.removeItem("margret_workspace");
  startPractice(SANDBOX);
  showToast("New workspace ready");
});
$("saveWorkspaceBtn").addEventListener("click", saveWorkspace);
$("saveCodeBtn").addEventListener("click", saveWorkspace);
$("downloadBtn").addEventListener("click", downloadCode);
$("downloadCodeBtn").addEventListener("click", downloadCode);
$("clearCodeBtn").addEventListener("click", clearEditor);
$("aiToggleBtn").addEventListener("click", () => $("settingsDrawer").classList.toggle("hidden"));
$("settingsCloseBtn").addEventListener("click", () => $("settingsDrawer").classList.add("hidden"));
$("toggleProviderBarBtn").addEventListener("click", () => $("providerBar").classList.toggle("hidden"));
$("brandHomeBtn").addEventListener("click", () => $("landingPage").classList.remove("hidden"));
$("landingStartBtn").addEventListener("click", () => {
  $("landingPage").classList.add("hidden");
  try { localStorage.setItem("margret_landing_seen", "1"); } catch {}
});
$("landingStudyBtn").addEventListener("click", () => {
  $("landingPage").classList.add("hidden");
  openSetup();
});
(function initTheme() {
  const saved = localStorage.getItem("margret_theme") || "charcoal";
  document.body.dataset.theme = saved;
  if ($("themeSelect")) {
    $("themeSelect").value = saved;
    $("themeSelect").addEventListener("change", (e) => {
      document.body.dataset.theme = e.target.value;
      try { localStorage.setItem("margret_theme", e.target.value); } catch {}
    });
  }
})();

$("examplesBtn").addEventListener("click", () => {
  const list = $("examplesList");
  list.innerHTML = "";
  EXAMPLES.forEach((ex) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "example-item";
    btn.innerHTML = `<div><strong>${escHtml(ex.title)}</strong><span>${escHtml(ex.desc)}</span></div><span class="mini-btn">Load</span>`;
    btn.addEventListener("click", () => {
      if (!practice) return showToast("Switch to Practice to load examples", "err");
      code.value = ex.code;
      errorLine = null;
      renderGutter();
      $("examplesDialog").close();
      showToast(`Loaded "${ex.title}"`, "ok");
    });
    list.appendChild(btn);
  });
  $("examplesDialog").showModal();
});
$("examplesCloseBtn").addEventListener("click", () => $("examplesDialog").close());

$("shortcutsBtn").addEventListener("click", () => $("shortcutsDialog").showModal());
$("shortcutsCloseBtn").addEventListener("click", () => $("shortcutsDialog").close());

$("helpBtn").addEventListener("click", () => $("welcomeDialog").showModal());
$("welcomeCloseBtn").addEventListener("click", () => {
  if ($("dontShowWelcome").checked) {
    try { localStorage.setItem("margret_welcome_seen", "1"); } catch {}
  }
  $("welcomeDialog").close();
});

/* ---------- setup dialog ---------- */
function openSetup() {
  const s = readSession();
  $("resumeRow").classList.toggle("hidden", !s);
  if (s) $("resumeText").textContent = `Resume participant ${s.participant} at task ${s.step + 1} of 4`;
  $("participantId").value = "";
  $("setupErr").textContent = "";
  if (!$("setupDialog").open) $("setupDialog").showModal();
}
$("setupDialog").addEventListener("cancel", (e) => e.preventDefault());
$("startStudyBtn").addEventListener("click", () => {
  const id = $("participantId").value.trim();
  if (!id) { $("setupErr").textContent = "Enter a participant ID, for example P1."; return; }
  if (cfg && cfg.public_mode && $("studyConsent") && !$("studyConsent").checked) {
    $("setupErr").textContent = "Please tick the consent checkbox before starting a recorded study session.";
    return;
  }
  if (lastStatus && !lastStatus.configured) { $("setupErr").textContent = `The AI is not ready yet (${lastStatus.label}: ${lastStatus.message}). Choose Practice and set it up in the AI provider bar first.`; return; }
  if (id.toLowerCase() === "practice") { $("setupErr").textContent = "That name is reserved. Use the Practice button instead."; return; }
  $("setupDialog").close();
  startStudy(id, 0);
});
$("participantId").addEventListener("keydown", (e) => { if (e.key === "Enter") $("startStudyBtn").click(); });
$("practiceBtn").addEventListener("click", () => {
  $("setupDialog").close();
  startPractice();
  try {
    if (!localStorage.getItem("margret_welcome_seen")) $("welcomeDialog").showModal();
  } catch {}
});
$("resumeBtn").addEventListener("click", () => { const s = readSession(); $("setupDialog").close(); startStudy(s.participant, s.step); });
$("sessionBtn").addEventListener("click", () => {
  if (!practice && running && !confirm("A task is running. Leave it? It will not be recorded as finished.")) return;
  if (running) {
    log("task_abandoned", { seconds: round1((Date.now() - taskStart) / 1000), ...ctr, input_seconds: round1(ctr.input_seconds) });
    running = false; clearInterval(timerId);
  }
  openSetup();
});

/* ---------- results / admin dashboard & public dialogs ---------- */
async function loadMetricsView() {
  const r = await fetch(API + "/api/metrics");
  if (r.status === 401) {
    $("adminAuthBox").classList.remove("hidden");
    $("metricsContent").classList.add("hidden");
    $("exportLinks").classList.add("hidden");
    $("adminLogoutBtn").classList.add("hidden");
    return;
  }
  const m = await r.json();
  $("adminAuthBox").classList.add("hidden");
  $("metricsContent").classList.remove("hidden");
  $("exportLinks").classList.remove("hidden");
  if (cfg && cfg.admin_required) $("adminLogoutBtn").classList.remove("hidden");
  const rows = [
    ["Tasks attempted", "tasks_attempted"], ["Tasks solved", "tasks_solved"], ["Solve rate (%)", "solve_rate_pct"],
    ["Avg seconds to solve", "avg_seconds_to_solve"], ["Avg questions to the AI per task", "avg_questions_per_task"],
    ["Avg runs per task", "avg_runs_per_task"], ["Avg words per message", "avg_words_per_message"],
    ["Avg seconds to say or type a message", "avg_seconds_to_say_or_type"], ["Avg AI response time (ms), provider call only", "avg_ai_latency_ms"],
    ["Avg round trip (ms), browser to AI and back", "avg_roundtrip_ms"],
    ["Marked the problem as found (%)", "identified_pct"], ["Avg seconds until the problem was found", "avg_seconds_to_identify"],
    ["Speech recognition errors", "recognition_errors"], ["Corrections (\"no, I meant...\")", "corrections"],
    ["Navigation commands handled locally", "local_commands"], ["AI fixes applied", "fixes_applied"],
  ];
  $("metricsNote").textContent = `${m.participants} participant(s) in the study so far. Practice sessions are not counted. AI used: ${m.configs.length ? m.configs.join(", ") : "none yet"}.` +
    (m.mixed_configs ? " WARNING: more than one AI provider or model was used, so voice and text are not fully comparable." : "");
  $("metricsTable").innerHTML = "<tr><th>Measure</th><th>Voice</th><th>Text</th></tr>" +
    rows.map(([label, k]) => `<tr><td>${label}</td><td>${m.voice[k] ?? "-"}</td><td>${m.text[k] ?? "-"}</td></tr>`).join("");
  $("csvTasks").href = API + "/api/export?kind=tasks";
  $("csvEvents").href = API + "/api/export?kind=events";
  try {
    const fb = await fetch(API + "/api/feedback");
    if (fb.ok) {
      const fdata = await fb.json();
      $("adminFeedbackBox").classList.remove("hidden");
      $("adminFeedbackList").innerHTML = (fdata.feedback || []).length
        ? fdata.feedback.map((x) => `<div><b>[${escHtml(x.category)}]</b> ${escHtml(x.message)}</div>`).join("")
        : "No feedback submitted yet.";
    }
  } catch {}
}
$("metricsBtn").addEventListener("click", async () => {
  try { await loadMetricsView(); $("metricsDialog").showModal(); } catch { addMsg("sys", "Cannot reach the backend."); }
});
$("adminLoginBtn").addEventListener("click", async () => {
  $("adminAuthErr").textContent = "";
  try {
    await postJSON("/api/admin/login", { token: $("adminTokenInput").value });
    $("adminTokenInput").value = "";
    await loadMetricsView();
  } catch (e) { $("adminAuthErr").textContent = e.message; }
});
$("adminLogoutBtn").addEventListener("click", async () => {
  await postJSON("/api/admin/logout", {});
  await loadMetricsView();
});
$("closeMetrics").addEventListener("click", () => $("metricsDialog").close());

$("aboutBtn").addEventListener("click", () => $("aboutDialog").showModal());
$("aboutCloseBtn").addEventListener("click", () => $("aboutDialog").close());
$("privacyBtn").addEventListener("click", () => $("privacyDialog").showModal());
$("privacyCloseBtn").addEventListener("click", () => $("privacyDialog").close());
$("termsBtn").addEventListener("click", () => $("termsDialog").showModal());
$("termsCloseBtn").addEventListener("click", () => $("termsDialog").close());
$("feedbackBtn").addEventListener("click", () => { $("feedbackText").value = ""; $("feedbackDialog").showModal(); });
$("feedbackCancelBtn").addEventListener("click", () => $("feedbackDialog").close());
$("feedbackSubmitBtn").addEventListener("click", async () => {
  try {
    await postJSON("/api/feedback", { category: $("feedbackCategory").value, message: $("feedbackText").value });
    $("feedbackDialog").close();
    showToast("Thank you for your feedback!", "ok");
  } catch (e) { showToast(e.message, "err"); }
});

/* ---------- AI provider selection ---------- */
let cfg = null, lastStatus = null;
const lockedConfig = () => !practice;
const activeModel = () => (cfg ? cfg.providers[cfg.provider].model : "");

async function postJSON(path, body) {
  const r = await fetch(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "request failed");
  return d;
}
function setCfgMsg(text, ok) {
  const el = $("cfgMsg");
  el.textContent = text || "";
  el.className = "pb-msg" + (ok === true ? " ok" : ok === false ? " bad" : "");
}
function fillModels(list, modelNames = {}) {
  const dl = $("modelList");
  dl.innerHTML = "";
  [...new Set(list)].forEach((m) => {
    const o = document.createElement("option");
    o.value = m;
    const friendly = modelNames && modelNames[m];
    if (friendly && friendly !== m) o.textContent = `${friendly} (${m})`;
    dl.appendChild(o);
  });
}
function renderLock() {
  const lock = lockedConfig();
  document.querySelectorAll("#providerToggle button, #modelInput, #keyInput, #urlInput, #saveEnv, #saveCfgBtn").forEach((el) => (el.disabled = lock));
  $("providerBar").classList.toggle("locked", lock);
  if (lock) setCfgMsg("Locked during the study so every task uses the same AI.");
  else if ($("cfgMsg").textContent.startsWith("Locked")) setCfgMsg("");
}
function renderProvider() {
  if (!cfg) return;
  const p = cfg.provider, pc = cfg.providers[p];
  document.querySelectorAll("#providerToggle button").forEach((b) => b.classList.toggle("active", b.dataset.provider === p));
  $("modelInput").value = pc.model;
  $("modelInput").placeholder = p === "anthropic" && (!pc.models || !pc.models.length) ? "enter API key to load models" : "select or type model";
  fillModels(pc.models, pc.model_names || {});
  $("keyField").classList.toggle("hidden", !pc.needs_key);
  $("saveEnvRow").classList.toggle("hidden", !pc.needs_key || !!cfg.public_mode);
  $("urlField").classList.toggle("hidden", p !== "ollama");
  if (p === "ollama") $("urlInput").value = pc.url || "";
  $("keyInput").value = "";
  const src = pc.key_source === "env" ? ".env" : "this session";
  $("keyInput").placeholder = pc.configured ? `key set (${src}), paste to replace` : "paste your API key";
  renderLock();
}
$("toggleKeyVis").addEventListener("click", () => {
  const inp = $("keyInput");
  inp.type = inp.type === "password" ? "text" : "password";
});
const autoFetchedProviders = new Set();
async function maybeFetchModels(p) {
  if (!cfg || autoFetchedProviders.has(p)) return;
  const pc = cfg.providers[p];
  if (!pc || !pc.needs_key || !pc.configured || (pc.models && pc.models.length)) return;
  autoFetchedProviders.add(p);
  try {
    const t = await postJSON("/api/config/test", { provider: p });
    if (t.models && t.models.length) {
      pc.models = t.models;
      pc.model_names = t.model_names || {};
    }
    if (t.model) pc.model = t.model;
    if (cfg.provider === p) renderProvider();
    pollStatus();
  } catch { /* ignore background fetch */ }
}
async function loadConfig() {
  try {
    cfg = await (await fetch(API + "/api/config")).json();
    renderProvider();
    maybeFetchModels(cfg.provider);
  } catch { /* backend offline */ }
}
document.querySelectorAll("#providerToggle button").forEach((b) => b.addEventListener("click", async () => {
  if (lockedConfig() || !cfg || b.dataset.provider === cfg.provider) return;
  try { cfg = await postJSON("/api/config", { provider: b.dataset.provider }); } catch (e) { setCfgMsg(e.message, false); return; }
  history = [];
  setCfgMsg("");
  renderProvider();
  maybeFetchModels(cfg.provider);
  addMsg("sys", `Switched to ${cfg.providers[cfg.provider].label}. The conversation was cleared so providers never mix.`);
  log("config_changed", { change: "provider" });
  pollStatus();
}));
$("saveCfgBtn").addEventListener("click", async () => {
  if (lockedConfig() || !cfg) return;
  const p = cfg.provider, pc = cfg.providers[p];
  const body = { provider: p, model: $("modelInput").value.trim() };
  const key = $("keyInput").value.trim();
  if (pc.needs_key && key) { body.api_key = key; body.save_to_env = $("saveEnv").checked; }
  if (p === "ollama") body.ollama_url = $("urlInput").value.trim();
  const modelChanged = body.model && body.model !== pc.model;
  setCfgMsg("Saving and testing...");
  $("saveCfgBtn").disabled = true;
  try { cfg = await postJSON("/api/config", body); } catch (e) { $("saveCfgBtn").disabled = false; setCfgMsg(e.message, false); return; }
  $("keyInput").value = "";
  $("keyInput").type = "password";
  if (modelChanged) { history = []; addMsg("sys", "Model changed. The conversation was cleared."); }
  let t;
  try { t = await postJSON("/api/config/test", { provider: p }); } catch (e) { $("saveCfgBtn").disabled = false; renderProvider(); setCfgMsg(e.message, false); return; }
  $("saveCfgBtn").disabled = false;
  if (t.models && t.models.length) {
    cfg.providers[p].models = p === "anthropic" ? t.models : [...new Set([...t.models, ...cfg.providers[p].models])];
    cfg.providers[p].model_names = t.model_names || {};
  }
  if (t.model) cfg.providers[p].model = t.model;
  renderProvider();
  setCfgMsg(t.message, t.ok);
  if (t.ok) showToast(`Connected to ${cfg.providers[p].label}`, "ok");
  log("config_changed", { change: "settings", test_ok: t.ok });
  pollStatus();
});
["keyInput", "modelInput", "urlInput"].forEach((id) => {
  $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") $("saveCfgBtn").click(); });
});

/* ---------- backend status ---------- */
async function pollStatus() {
  const pill = $("aiInfo");
  try {
    const d = await (await fetch(API + "/api/status")).json();
    lastStatus = d;
    $("banner").classList.add("hidden");
    if (!cfg || cfg.provider !== d.provider) loadConfig();
    pill.textContent = d.configured ? `${d.label} · ${d.model}` : `${d.label} · ${d.message}`;
    pill.className = "pill " + (d.configured ? "ok" : "bad");
    $("setupAi").textContent = d.configured ? `AI ready: ${d.label}, ${d.model}.` : `AI not ready: ${d.label}, ${d.message}. Choose Practice to set it up.`;
    $("setupAi").style.color = d.configured ? "var(--ok)" : "var(--err)";
  } catch {
    $("banner").classList.remove("hidden");
    pill.textContent = "backend offline";
    pill.className = "pill bad";
  }
}

/* ---------- init ---------- */
setupRecognizer();
startPractice();
applyUI();
loadConfig().then(() => {
  const seenLanding = (() => { try { return !!localStorage.getItem("margret_landing_seen"); } catch { return false; } })();
  if (cfg && cfg.public_mode) {
    if (!seenLanding) $("landingPage").classList.remove("hidden");
  } else {
    openSetup();
  }
});
pollStatus();
setInterval(pollStatus, 8000);
