import json, os, subprocess, sys, time, requests
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); SP = os.path.join(HERE, "_work"); APP = f"{SP}/testapp"
import shutil; os.makedirs(SP, exist_ok=True); shutil.rmtree(APP, ignore_errors=True); os.makedirs(APP + "/logs")
shutil.copy(ROOT + "/app.py", APP); shutil.copytree(ROOT + "/static", APP + "/static"); URL = "http://127.0.0.1:5050"
GOOD = "good-key-aaaaaaaaaaaaaaaaaaaaaaaa"; BAD = "bad-key-aaaaaaaaaaaaaaaaaaaaaaaaa"; RATE = "rate-key-aaaaaaaaaaaaaaaaaaaaaaaa"
OVER = "over-key-aaaaaaaaaaaaaaaaaaaaaaaa"; CREDIT = "credit-key-aaaaaaaaaaaaaaaaaaaaaa"
SECRETS = [GOOD, BAD, RATE, OVER, CREDIT]
results = []; ALL_RESPONSES = []
def check(name, cond, extra=""):
    results.append(bool(cond)); print(("PASS  " if cond else "FAIL  ") + name + ("" if cond else f"   -> {extra}"))
def start(env_extra=None, log="server.log"):
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k not in ("ANTHROPIC_MODEL","GEMINI_MODEL","OLLAMA_MODEL")}
    env.update({"PORT": "5050", "ANTHROPIC_BASE_URL": "http://127.0.0.1:18081", "GEMINI_BASE_URL": "http://127.0.0.1:18082", "OLLAMA_URL": "http://127.0.0.1:18083"})
    env.update(env_extra or {})
    p = subprocess.Popen([sys.executable, "app.py"], cwd=APP, env=env, stdout=open(f"{SP}/{log}", "w"), stderr=subprocess.STDOUT)
    for _ in range(40):
        try: requests.get(URL + "/api/status", timeout=1); return p
        except Exception: time.sleep(0.25)
    raise RuntimeError("server did not start")
def stop(p): p.terminate(); p.wait()
def api(method, path, **kw):
    r = requests.request(method, URL + path, timeout=30, **kw); ALL_RESPONSES.append(r.text)
    try: return r.status_code, r.json()
    except Exception: return r.status_code, {}
def cfg(**b): return api("POST", "/api/config", json=b)
def test(provider): return api("POST", "/api/config/test", json={"provider": provider})[1]
def chat(msg="why is the average wrong?", history=None):
    return api("POST", "/api/chat", json={"message": msg, "code": "def average(n):\n    return sum(n)/len(n)+1\n", "cursor_line": 2, "last_run": None, "history": history or []})
def clean():
    for f in ("settings.json", ".env"): 
        try: os.remove(f"{APP}/{f}")
        except FileNotFoundError: pass
    try: os.remove(f"{SP}/mock_requests.jsonl")
    except FileNotFoundError: pass

print("\n== TEST 4: no credentials at all ==")
clean(); p = start()
c, st = api("GET", "/api/status"); check("default provider is Anthropic, no hardcoded model", st["provider"] == "anthropic" and st["model"] == "", st)
check("Anthropic reports 'not configured'", st["configured"] is False, st)
c, cf = api("GET", "/api/config"); check("config lists all three providers and no hardcoded Anthropic models", set(cf["providers"]) == {"anthropic", "ollama", "gemini"} and cf["provider"] == "anthropic" and cf["providers"]["anthropic"]["models"] == [])
c, r = chat(); check("chat without key -> 400 not_configured", c == 400 and r["code"] == "not_configured", (c, r))
check("message explains how to configure and says no silent switch", "API key" in r["error"] and "will not switch" in r["error"], r)
check("provider still Anthropic afterwards (no silent fallback)", api("GET", "/api/status")[1]["provider"] == "anthropic")
cfg(provider="ollama"); c, r = chat(); check("Ollama works without any key", c == 200 and r["provider"] == "ollama" and r["model"] == "llama3.1", (c, r))
cfg(provider="gemini"); c, r = chat(); check("Gemini without key -> clear message, no crash", c == 400 and r["code"] == "not_configured" and "Gemini" in r["error"], (c, r))
check("server still alive after missing optional creds", api("GET", "/api/status")[0] == 200)
c, r = chat(""); check("empty input rejected", c == 400 and r["code"] == "empty", (c, r))
stop(p)

print("\n== TEST 1: Anthropic (default) ==")
clean(); p = start()
c, v = cfg(provider="anthropic", api_key=GOOD)
check("save key ok without hardcoded model, response never contains the key", c == 200 and GOOD not in json.dumps(v) and v["providers"]["anthropic"]["configured"] is True, v)
t = test("anthropic"); check("test connection ok, fetches dynamic models with friendly names", t["ok"] is True and t["model"] == "claude-sonnet-4-20250514" and t["model_names"].get("claude-sonnet-4-20250514") == "Claude Sonnet 4", t)
c, r = chat(); check("text question answered by Anthropic", c == 200 and r["provider"] == "anthropic" and "average" in r["speech"].lower() and isinstance(r["latency_ms"], int), (c, r))
cfg(provider="anthropic", model="claude-opus-4-20250514"); c, r = chat(); check("can select another Claude model", c == 200 and r["model"] == "claude-opus-4-20250514", (c, r))
cfg(provider="anthropic", model="claude-nonexistent-9"); t = test("anthropic"); c, r = chat()
check("unsupported model: test says so with bad_model code", t["ok"] is False and t.get("code") == "bad_model" and "does not offer" in t["message"], t)
check("unsupported model: chat -> bad_model", c == 502 and r["code"] == "bad_model", (c, r))
cfg(provider="anthropic", model="claude-sonnet-4-20250514")
for key, code, word in ((BAD, "invalid_key", "rejected"), (RATE, "rate_limit", "rate limit"), (OVER, "unavailable", "unavailable"), (CREDIT, "billing", "configure anthropic billing"), ("bill402-key-aaaaaaaaaaaaaaaaaaaaa", "billing", "configure anthropic billing")):
    cfg(provider="anthropic", api_key=key); c, r = chat()
    check(f"Anthropic {code}", c == 502 and r["code"] == code and word in r["error"].lower(), (c, r))
    check(f"Anthropic {code} does not silently switch provider", api("GET", "/api/status")[1]["provider"] == "anthropic")
cfg(provider="anthropic", api_key=BAD); check("invalid key caught by test button", test("anthropic")["code"] == "invalid_key")
c, r = cfg(provider="anthropic", api_key="short"); check("malformed key rejected", c == 400 and r["code"] == "bad_key", (c, r))
c, r = cfg(provider="anthropic", api_key="has space in it aaaaaaaaaaaaaaaaaaaa"); check("key with spaces rejected", c == 400)
c, r = cfg(provider="nonsense"); check("unknown provider rejected", c == 400)
stop(p)

print("\n== TEST 1b: cloud network failure ==")
p = start({"ANTHROPIC_BASE_URL": "http://127.0.0.1:1", "ANTHROPIC_API_KEY": GOOD}); c, r = chat()
check("unreachable Anthropic -> network message", c == 502 and r["code"] == "network" and "internet" in r["error"], (c, r)); stop(p)

print("\n== TEST 2: Ollama ==")
clean(); p = start(); cfg(provider="ollama")
t = test("ollama"); check("llama3.1 default + installed", t["ok"] is True and "llama3.1" in t["message"], t)
c, r = chat(); check("Ollama answers", c == 200 and r["provider"] == "ollama" and r["model"] == "llama3.1", (c, r))
check("status reachable", api("GET", "/api/status")[1]["reachable"] is True)
cfg(provider="ollama", model="missing"); t = test("ollama"); c, r = chat()
check("model not installed: test says ollama pull", t["ok"] is False and "ollama pull missing" in t["message"], t)
check("model not installed: chat -> model_missing", c == 502 and r["code"] == "model_missing", (c, r))
cfg(provider="ollama", model="llama3.1", ollama_url="http://127.0.0.1:1"); c, r = chat()
check("Ollama not running -> clear message", c == 502 and r["code"] == "network" and "not running" in r["error"], (c, r))
st = api("GET", "/api/status")[1]; check("status shows Ollama not running", st["reachable"] is False, st)
cfg(provider="ollama", ollama_url="http://127.0.0.1:18083"); c, r = cfg(provider="ollama", ollama_url="javascript:alert(1)"); check("bad Ollama address rejected", c == 400, (c, r))
stop(p)

print("\n== TEST 3: Gemini ==")
clean(); p = start(); c, v = cfg(provider="gemini", api_key=GOOD, model="gemini-2.5-flash")
check("Gemini key saved, not echoed", c == 200 and GOOD not in json.dumps(v))
t = test("gemini"); check("Gemini test ok (only generateContent models listed)", t["ok"] is True and "embedding-001" not in t["models"], t)
c, r = chat(); check("Gemini answers", c == 200 and r["provider"] == "gemini" and "average" in r["speech"].lower(), (c, r))
cfg(provider="gemini", model="gemini-2.5-pro"); c, r = chat(); check("can select another Gemini model", c == 200 and r["model"] == "gemini-2.5-pro", (c, r))
cfg(provider="gemini", model="nope"); c, r = chat(); t = test("gemini")
check("Gemini unsupported model", c == 502 and r["code"] == "bad_model" and t["ok"] is False, (c, r, t))
cfg(provider="gemini", model="gemini-2.5-flash")
for key, code in ((BAD, "invalid_key"), (RATE, "rate_limit"), (OVER, "unavailable")):
    cfg(provider="gemini", api_key=key); c, r = chat(); check(f"Gemini {code}", c == 502 and r["code"] == code, (c, r))
stop(p)

print("\n== API key security ==")
srv = open(f"{SP}/server.log").read()
check("no key in any API response", not any(s in t for s in SECRETS for t in ALL_RESPONSES))
check("no key in server console output", not any(s in srv for s in SECRETS))
check("no key in settings.json", not os.path.exists(f"{APP}/settings.json") or not any(s in open(f"{APP}/settings.json").read() for s in SECRETS))
check("no .env written unless asked", not os.path.exists(f"{APP}/.env"))
recs = [json.loads(l) for l in open(f"{SP}/mock_requests.jsonl")]
check("Gemini key sent in a header, never in the URL", all(not r["body"].get("_key_in_url") for r in recs if r["provider"] == "gemini"))
p = start(); open(f"{APP}/.env", "w").write("# my file\nOLLAMA_MODEL=llama3.1\nANTHROPIC_API_KEY=\nOTHER=keep\n")
cfg(provider="anthropic", api_key=GOOD, save_to_env=True); env = open(f"{APP}/.env").read()
check("'remember key' rewrites only the key line", env.count("ANTHROPIC_API_KEY=" + GOOD) == 1 and "# my file" in env and "OTHER=keep" in env and "OLLAMA_MODEL=llama3.1" in env, env)
stop(p)
r1 = requests.Session()
p = start(); h = lambda o: requests.get(URL + "/api/status", headers={"Origin": o}).headers.get("Access-Control-Allow-Origin")
check("CORS allows localhost pages", h("http://localhost:5500") == "http://localhost:5500")
check("CORS blocks other websites", h("http://evil.example") is None); stop(p)

print("\n== TEST 7: default provider and saved preferences ==")
clean(); p = start(); check("fresh start -> Anthropic default", api("GET", "/api/config")[1]["provider"] == "anthropic" and not api("GET", "/api/config")[1]["settings_saved"])
cfg(provider="gemini", model="gemini-2.5-pro"); stop(p)
saved = json.load(open(f"{APP}/settings.json")); check("only user-chosen model saved", saved["models"] == {"gemini": "gemini-2.5-pro"} and saved["provider"] == "gemini", saved)
p = start({"ANTHROPIC_MODEL": "claude-haiku-4-5-20251001"}); v = api("GET", "/api/config")[1]
check("saved provider+model kept after restart (not overwritten)", v["provider"] == "gemini" and v["providers"]["gemini"]["model"] == "gemini-2.5-pro", v)
check("unsaved models still follow .env/env", v["providers"]["anthropic"]["model"] == "claude-haiku-4-5-20251001", v); stop(p)
open(f"{APP}/settings.json", "w").write("{not json"); p = start(); check("corrupt settings ignored, default Anthropic", api("GET", "/api/config")[1]["provider"] == "anthropic"); stop(p)
os.remove(f"{APP}/settings.json"); p = start(); check("no settings -> Anthropic again", api("GET", "/api/config")[1]["provider"] == "anthropic"); stop(p)

print("\n== TEST 8: session isolation & sandboxed execution (public mode) ==")
clean(); p = start({"ANTHROPIC_API_KEY": "", "MARGRET_PUBLIC": "1"})
sA = requests.Session(); sB = requests.Session()
sA.post(URL + "/api/config", json={"provider": "anthropic", "api_key": GOOD, "model": "claude-opus-4-20250514"})
sB.post(URL + "/api/config", json={"provider": "gemini", "api_key": BAD, "model": "gemini-2.5-flash"})
cfgA = sA.get(URL + "/api/config").json(); cfgB = sB.get(URL + "/api/config").json()
check("two sessions have isolated providers and models", cfgA["provider"] == "anthropic" and cfgA["providers"]["anthropic"]["model"] == "claude-opus-4-20250514" and cfgB["provider"] == "gemini", (cfgA["provider"], cfgB["provider"]))
check("User A key does not leak into User B", cfgB["providers"]["anthropic"]["configured"] is False, cfgB["providers"]["anthropic"])
stop(p)
p = start({"ANTHROPIC_API_KEY": GOOD})
run_res = api("POST", "/api/run", json={"code": "import os\nprint('KEY' in str(os.environ.get('ANTHROPIC_API_KEY', '')))\nprint(1 + 2)\n"})[1]
check("sandboxed execution hides env secrets and returns duration_ms", run_res["status"] == "ok" and "False" in run_res["stdout"] and "3" in run_res["stdout"] and isinstance(run_res.get("duration_ms"), int), run_res)
err_res = api("POST", "/api/run", json={"code": "print(1 / 0)\n"})[1]
check("execution error returns formatted stderr and error status", err_res["status"] == "error" and "ZeroDivisionError" in err_res["stderr"], err_res)
stop(p)

print("\n== TEST 9: public mode security (admin auth, SSRF, CSRF, execution disable, health) ==")
db_path = f"{SP}/test_sessions.db"
try: os.remove(db_path)
except FileNotFoundError: pass
clean(); p = start({"ANTHROPIC_API_KEY": "", "MARGRET_PUBLIC": "1", "MARGRET_ADMIN_TOKEN": "secret-admin-token-123", "MARGRET_SESSION_DB": db_path})
h = requests.get(URL + "/health").json()
check("health endpoint ok in public mode", h["status"] == "ok" and h["public_mode"] is True and h["execution_enabled"] is False, h)
pub = requests.Session()
r_cfg = pub.post(URL + "/api/config", json={"provider": "anthropic", "api_key": GOOD}, headers={"X-Forwarded-Proto": "https"})
sc = r_cfg.headers.get("Set-Cookie", "")
check("session cookie sets HttpOnly, SameSite=Lax, and Secure behind HTTPS proxy", "HttpOnly" in sc and "SameSite=Lax" in sc and "Secure" in sc, sc)
import sqlite3 as _sq
db_rows = _sq.connect(db_path).execute("SELECT data FROM sessions").fetchall()
check("plaintext API keys are NEVER stored in SQLite session DB", db_rows and not any(GOOD in row[0] for row in db_rows), db_rows)
check("unauthorized /api/metrics returns 401", pub.get(URL + "/api/metrics").status_code == 401)
check("unauthorized /api/export returns 401", pub.get(URL + "/api/export?kind=tasks").status_code == 401)
check("unauthorized GET /api/feedback returns 401", pub.get(URL + "/api/feedback").status_code == 401)
check("wrong admin token rejected", pub.post(URL + "/api/admin/login", json={"token": "wrong"}).status_code == 401)
sid_before = pub.cookies.get("margret_sid")
r_adm = pub.post(URL + "/api/admin/login", json={"token": "secret-admin-token-123"})
sid_after = pub.cookies.get("margret_sid")
check("valid admin token unlocks metrics/export and rotates session ID", r_adm.status_code == 200 and sid_after and sid_after != sid_before and pub.get(URL + "/api/metrics").status_code == 200 and pub.get(URL + "/api/export?kind=tasks").status_code == 200)
pub.post(URL + "/api/admin/logout")
check("admin logout re-locks metrics", pub.get(URL + "/api/metrics").status_code == 401)
for bad_u in ("http://169.254.169.254", "http://127.0.0.1:11434", "http://localhost:11434", "http://10.0.0.5:11434"):
    r_u = pub.post(URL + "/api/config", json={"provider": "ollama", "ollama_url": bad_u})
    check(f"public mode blocks internal/metadata Ollama URL {bad_u}", r_u.status_code == 400 and r_u.json().get("code") == "bad_url", (r_u.status_code, r_u.text))
check("public mode disables /api/run", pub.post(URL + "/api/run", json={"code": "print(1)"}).status_code == 403)
check("public mode disables /api/check", pub.post(URL + "/api/check", json={"task": "t1", "code": ""}).status_code == 403)
check("CSRF blocks cross-origin POST in public mode", pub.post(URL + "/api/feedback", headers={"Origin": "http://evil.example"}, json={"message": "hi"}).status_code == 403)
check("same-origin feedback succeeds", pub.post(URL + "/api/feedback", json={"category": "suggestion", "message": "Great workspace!"}).status_code == 200)
check("admin can read feedback", pub.post(URL + "/api/admin/login", json={"token": "secret-admin-token-123"}).status_code == 200 and "Great workspace!" in pub.get(URL + "/api/feedback").text)
pub.post(URL + "/api/admin/logout")
check("authorized participant study log accepted in public mode", pub.post(URL + "/api/log", json={"type": "task_end", "participant": "P1", "mode": "voice", "completed": True}).status_code == 200)
check("practice log ignored in public mode", pub.post(URL + "/api/log", json={"type": "task_end", "participant": "practice"}).json().get("ignored") is True)
check("invalid log event rejected", pub.post(URL + "/api/log", json={"type": "bogus_event"}).status_code == 400)
stop(p)

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
