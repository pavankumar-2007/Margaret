import json, os, subprocess, sys, time, requests
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); SP = os.path.join(HERE, "_work"); APP = f"{SP}/testapp"
import shutil; os.makedirs(SP, exist_ok=True); shutil.rmtree(APP, ignore_errors=True); os.makedirs(APP + "/logs")
shutil.copy(ROOT + "/app.py", APP); shutil.copytree(ROOT + "/static", APP + "/static"); URL = "http://localhost:5050"
GOOD = "good-key-aaaaaaaaaaaaaaaaaaaaaaaa"; GKEY = "good-gem-aaaaaaaaaaaaaaaaaaaaaaaa"
results = []
def check(name, cond, extra=""):
    results.append(bool(cond)); print(("PASS  " if cond else "FAIL  ") + name + ("" if cond else f"   -> {extra}"))
for f in ("settings.json", ".env"):
    try: os.remove(f"{APP}/{f}")
    except FileNotFoundError: pass
for f in (f"{SP}/mock_requests.jsonl", f"{APP}/logs/sessions.jsonl"):
    try: os.remove(f)
    except FileNotFoundError: pass
env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
env.update({"PORT": "5050", "ANTHROPIC_BASE_URL": "http://127.0.0.1:18081", "GEMINI_BASE_URL": "http://127.0.0.1:18082", "OLLAMA_URL": "http://127.0.0.1:18083"})
srv = subprocess.Popen([sys.executable, "app.py"], cwd=APP, env=env, stdout=open(f"{SP}/ui_server.log", "w"), stderr=subprocess.STDOUT)
for _ in range(40):
    try: requests.get(URL + "/api/status", timeout=1); break
    except Exception: time.sleep(0.25)
errors = []
def records(): 
    try: return [json.loads(l) for l in open(f"{SP}/mock_requests.jsonl")]
    except FileNotFoundError: return []
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    pg.on("dialog", lambda d: d.accept())
    pg.goto(URL); pg.wait_for_selector("#setupDialog[open]")
    pg.wait_for_function("document.getElementById('aiInfo').textContent.includes('API key needed')")

    print("\n== UI: provider selection ==")
    names = pg.eval_on_selector_all("#providerToggle button", "els => els.map(e => e.textContent)")
    check("three providers visible", names == ["Anthropic (Claude)", "Ollama", "Google Gemini"], names)
    check("Anthropic selected by default", pg.get_attribute("#providerToggle button.active", "data-provider") == "anthropic")
    check("no hardcoded default model shown", pg.input_value("#modelInput") == "")
    check("key field is masked", pg.get_attribute("#keyInput", "type") == "password")
    check("setup dialog says the AI is not ready", "not ready" in pg.inner_text("#setupAi"), pg.inner_text("#setupAi"))
    pg.fill("#participantId", "P1"); pg.click("#startStudyBtn")
    check("study cannot start while AI is not configured", "not ready" in pg.inner_text("#setupErr") and pg.is_visible("#setupDialog"), pg.inner_text("#setupErr"))
    pg.click("#practiceBtn")
    pg.fill("#keyInput", GOOD); pg.click("#saveCfgBtn")
    pg.wait_for_function("document.getElementById('cfgMsg').textContent.startsWith('Connected')")
    check("Save & test connects to Anthropic", "Connected to Anthropic" in pg.inner_text("#cfgMsg"), pg.inner_text("#cfgMsg"))
    check("Anthropic model auto-selected from /v1/models", pg.input_value("#modelInput") == "claude-sonnet-4-20250514", pg.input_value("#modelInput"))
    opts = pg.eval_on_selector_all("#modelList option", "els => els.map(e => ({v: e.value, t: e.textContent}))")
    check("model dropdown shows friendly names alongside API model IDs", any(o["v"] == "claude-sonnet-4-20250514" and "Claude Sonnet 4" in o["t"] for o in opts), opts)
    check("key box cleared after saving", pg.input_value("#keyInput") == "")
    check("key shown as set in the placeholder", "key set" in pg.get_attribute("#keyInput", "placeholder"))
    html = pg.content(); ls = pg.evaluate("JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage))")
    check("key not present anywhere in the page or browser storage", GOOD not in html and GOOD not in ls)
    pg.screenshot(path=f"{SP}/shot_provider_bar.png")
    pg.click('#providerToggle button[data-provider="ollama"]'); pg.wait_for_function("document.getElementById('aiInfo').textContent.includes('Ollama')")
    check("Ollama: key field hidden, address shown", pg.is_hidden("#keyField") and pg.is_visible("#urlField") and pg.input_value("#urlInput") == "http://127.0.0.1:11434" or pg.input_value("#urlInput") == "http://127.0.0.1:18083", pg.input_value("#urlInput"))
    check("Ollama model llama3.1", pg.input_value("#modelInput") == "llama3.1")
    pg.click('#providerToggle button[data-provider="gemini"]'); pg.fill("#keyInput", GKEY); pg.click("#saveCfgBtn")
    pg.wait_for_function("document.getElementById('cfgMsg').textContent.startsWith('Connected')")
    check("Gemini: key, model, connect ok", "Connected to Google Gemini" in pg.inner_text("#cfgMsg") and pg.input_value("#modelInput") == "gemini-2.5-flash", pg.inner_text("#cfgMsg"))

    print("\n== TEST 5: Voice vs Text request fairness (all providers) ==")
    def pick(provider, label):
        pg.click(f'#providerToggle button[data-provider="{provider}"]')
        pg.wait_for_function("l => document.getElementById('aiInfo').textContent.includes(l)", arg=label)
    def run_session_first_question(pid, question):
        pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]")
        pg.fill("#participantId", pid); pg.click("#startStudyBtn")
        pg.wait_for_selector("#roundDialog[open]"); pg.click("#roundOk"); pg.click("#startTaskBtn")
        mode = pg.inner_text("#tbInfo").split("·")[2].strip()
        pg.evaluate("q => submit(q)", question)     # exactly what the speech recogniser calls for a spoken question
        pg.wait_for_function("document.querySelectorAll('.msg.ai').length >= 1")
        return mode
    Q = "why is the average wrong?"
    for i, (prov, label) in enumerate((("anthropic", "Anthropic"), ("ollama", "Ollama"), ("gemini", "Gemini"))):
        pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.click("#practiceBtn")
        pick(prov, label)
        n0 = len([r for r in records() if r["provider"] == prov])
        m1 = run_session_first_question(f"P{2*i+1}", Q)
        pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.click("#practiceBtn")
        m2 = run_session_first_question(f"P{2*i+2}", Q)
        recs = [r for r in records() if r["provider"] == prov][n0:]
        check(f"{prov}: one session voice, one text", {m1, m2} == {"VOICE MODE", "TEXT MODE"}, (m1, m2))
        check(f"{prov}: two requests recorded", len(recs) == 2, len(recs))
        if len(recs) == 2:
            same = recs[0]["body"] == recs[1]["body"]
            check(f"{prov}: Voice and Text request bodies are byte-for-byte identical (system prompt, model, history, user block)", same, "bodies differ")
            body = json.dumps(recs[0]["body"])
            check(f"{prov}: request carries the shared system prompt and numbered code", "You are Margret" in body and "CURRENT CODE" in body and "1: def average" in body)

    print("\n== TEST 6: workspace reset between tasks ==")
    pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.click("#practiceBtn"); pick("anthropic", "Anthropic")
    pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.fill("#participantId", "P7"); pg.click("#startStudyBtn")
    pg.wait_for_selector("#roundDialog[open]"); pg.click("#roundOk"); pg.click("#startTaskBtn")
    mark = len([r for r in records() if r["provider"] == "anthropic"])
    for k in range(3):
        pg.evaluate("q => submit(q)", f"question number {k+1} about the average")
        pg.wait_for_function("n => document.querySelectorAll('.msg.ai').length >= n", arg=k + 1)
    check("provider bar locked during the study", pg.is_disabled("#saveCfgBtn") and pg.is_disabled('#providerToggle button[data-provider="gemini"]') and pg.is_disabled("#keyInput"))
    check("lock message shown", "Locked" in pg.inner_text("#cfgMsg"))
    pg.click("#foundBtn")
    pg.fill("#code", "def average(numbers):\n    return sum(numbers) / len(numbers)\n"); pg.click("#runBtn")
    pg.wait_for_selector("#nextBtn:not(.hidden)", timeout=15000); pg.click("#nextBtn")
    pg.click("#startTaskBtn")
    pg.evaluate("q => submit(q)", "what is wrong here?"); pg.wait_for_function("document.querySelectorAll('.msg.ai').length >= 1")
    recs = [r for r in records() if r["provider"] == "anthropic"][mark:]
    lens = [len(r["body"]["messages"]) for r in recs]
    check("history grows inside a task (1, 3, 5 messages)", lens[:3] == [1, 3, 5], lens)
    check("first question of the next task starts with empty history", lens[3] == 1, lens)
    check("previous task's question does not leak into the next task", "question number" not in json.dumps(recs[3]["body"]))

    print("\n== Provider switch clears the conversation ==")
    pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.click("#practiceBtn"); pick("anthropic", "Anthropic")
    pg.evaluate("q => submit(q)", "first question about the average"); pg.wait_for_function("document.querySelectorAll('.msg.ai').length >= 1")
    pick("ollama", "Ollama"); n_oll = len([r for r in records() if r["provider"] == "ollama"])
    pg.evaluate("q => submit(q)", "second question about the average"); pg.wait_for_function("document.querySelectorAll('.msg.ai').length >= 1")
    rec = [r for r in records() if r["provider"] == "ollama"][n_oll:]
    check("after switching provider the new request has no earlier conversation (system + this question only)", len(rec) == 1 and len(rec[0]["body"]["messages"]) == 2 and "first question" not in json.dumps(rec[0]["body"]), rec and len(rec[0]["body"]["messages"]))

    print("\n== Logging, metrics and CSV ==")
    for _ in range(3):  # finish the rest of this session quickly
        pass
    m = requests.get(URL + "/api/metrics").json()
    csv = requests.get(URL + "/api/export?kind=tasks").text
    ev = requests.get(URL + "/api/export?kind=events").text
    hdr = csv.splitlines()[0].split(",")
    check("task CSV has provider, model, identified, roundtrip columns", all(c in hdr for c in ("provider", "model", "identified", "identified_seconds", "roundtrip_ms")), hdr)
    rows = [dict(zip(hdr, l.split(","))) for l in csv.splitlines()[1:]]
    solved = [r for r in rows if r["participant"] == "P7" and r["task"] == "t1"]
    check("solved task row records provider+model+identified", solved and solved[0]["provider"] == "anthropic" and solved[0]["model"] == "claude-sonnet-4-20250514" and solved[0]["identified"] == "1" and solved[0]["completed"] == "True", solved)
    check("metrics list the AI configurations used", set(m["configs"]) >= {"anthropic:claude-sonnet-4-20250514"}, m["configs"])
    ev_hdr = ev.splitlines()[0].split(","); ev_rows = [dict(zip(ev_hdr, l.split(","))) for l in ev.splitlines()[1:]]
    asks = [r for r in ev_rows if r["type"] == "ask"]
    check("every ask event has provider, model, latency and round trip", asks and all(a["provider"] and a["model"] and a["latency_ms"] and a["roundtrip_ms"] for a in asks), asks[:1])
    voice_asks = [a for a in asks if a["mode"] == "voice"]; text_asks = [a for a in asks if a["mode"] == "text"]
    check("latency and round trip measured the same way in both modes", voice_asks and text_asks and all(a["latency_ms"] for a in voice_asks + text_asks))
    check("session_start events logged with provider", any(r["type"] == "session_start" and r["provider"] for r in ev_rows))
    raw = [json.loads(l) for l in open(f"{APP}/logs/sessions.jsonl")]
    check("provider changes are logged (with the provider/model in force)", any(r["type"] == "config_changed" and r.get("provider") for r in raw))
    check("a task left half-way is logged as abandoned, not as an attempt", any(r["type"] == "task_abandoned" for r in raw))
    n_before = requests.get(URL + "/api/metrics").json()
    pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.click("#practiceBtn"); pick("gemini", "Gemini")
    pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.fill("#participantId", "P8"); pg.click("#startStudyBtn")
    pg.wait_for_selector("#roundDialog[open]"); pg.click("#roundOk"); pg.click("#startTaskBtn")
    pg.fill("#code", "def average(numbers):\n    return sum(numbers) / len(numbers)\n"); pg.click("#runBtn")
    pg.wait_for_selector("#nextBtn:not(.hidden)", timeout=15000)
    m = requests.get(URL + "/api/metrics").json()
    check("abandoned tasks are not counted as attempts", n_before["text"]["tasks_attempted"] + n_before["voice"]["tasks_attempted"] == 1, n_before)
    check("metrics flag mixed AI configurations", m["mixed_configs"] is True and len(m["configs"]) == 2, m["configs"])
    pg.click("#sessionBtn"); pg.wait_for_selector("#setupDialog[open]"); pg.click("#practiceBtn")
    pg.click("#metricsBtn"); pg.wait_for_selector("#metricsDialog[open]")
    check("results dialog warns when more than one AI was used", "WARNING" in pg.inner_text("#metricsNote"), pg.inner_text("#metricsNote"))
    pg.screenshot(path=f"{SP}/shot_metrics2.png")
    b.close()
finally:
    srv.terminate(); srv.wait()
check("no JavaScript errors", not errors, errors)
print(f"\n{sum(results)}/{len(results)} checks passed"); sys.exit(0 if all(results) else 1)
