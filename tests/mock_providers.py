"""Fake Anthropic (18081), Gemini (18082) and Ollama (18083) servers for testing Margret.
Behaviour is chosen by the API key / model name. Every chat request is recorded to REC."""
import json, sys, threading, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
REC = sys.argv[1]
FIX = "def average(numbers):\n    total = 0\n    for n in numbers:\n        total += n\n    return total / len(numbers)\n\nscores = [70, 80, 90]\nprint(\"Average:\", average(scores))\n"
def reply_json(user_text):
    return json.dumps({"speech": "Line 5 adds one to the average. I can remove that.",
                       "new_code": FIX if "average" in user_text else None, "goto_line": 5, "explanation": None})
def record(provider, path, body):
    with open(REC, "a") as f: f.write(json.dumps({"provider": provider, "path": path, "body": body}) + "\n")

class Base(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_obj(self, code, obj):
        out = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(out)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}

class Anthropic(Base):
    def key(self): return self.headers.get("x-api-key", "")
    def fail(self):
        k = self.key()
        if k.startswith("bad"):    return self.send_obj(401, {"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}) or True
        if k.startswith("rate"):   return self.send_obj(429, {"type":"error","error":{"type":"rate_limit_error","message":"rate limited"}}) or True
        if k.startswith("over"):   return self.send_obj(529, {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}) or True
        if k.startswith("credit"): return self.send_obj(400, {"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API."}}) or True
        if k.startswith("bill402"): return self.send_obj(402, {"type":"error","error":{"type":"billing_error","message":"Payment required"}}) or True
    def do_GET(self):
        if self.fail(): return
        self.send_obj(200, {"data":[
            {"id":"claude-sonnet-4-20250514","display_name":"Claude Sonnet 4"},
            {"id":"claude-haiku-4-5-20251001","display_name":"Claude Haiku 4.5"},
            {"id":"claude-opus-4-20250514","display_name":"Claude Opus 4"},
        ], "has_more": False})
    def do_POST(self):
        b = self.body()
        if self.fail(): return
        record("anthropic", self.path, b)
        if b.get("model") not in ("claude-sonnet-4-20250514","claude-haiku-4-5-20251001","claude-opus-4-20250514"):
            return self.send_obj(404, {"type":"error","error":{"type":"not_found_error","message":"model: %s" % b.get("model")}})
        self.send_obj(200, {"content":[{"type":"text","text": reply_json(b["messages"][-1]["content"])}]})

class Gemini(Base):
    def key(self): return self.headers.get("x-goog-api-key", "")
    def fail(self):
        k = self.key()
        if k.startswith("bad"):  return self.send_obj(400, {"error":{"code":400,"message":"API key not valid. Please pass a valid API key.","status":"INVALID_ARGUMENT"}}) or True
        if k.startswith("rate"): return self.send_obj(429, {"error":{"code":429,"message":"Quota exceeded","status":"RESOURCE_EXHAUSTED"}}) or True
        if k.startswith("over"): return self.send_obj(503, {"error":{"code":503,"message":"The model is overloaded.","status":"UNAVAILABLE"}}) or True
    def do_GET(self):
        if self.fail(): return
        self.send_obj(200, {"models":[{"name":"models/gemini-2.5-flash","supportedGenerationMethods":["generateContent"]},
                                       {"name":"models/gemini-2.5-pro","supportedGenerationMethods":["generateContent"]},
                                       {"name":"models/embedding-001","supportedGenerationMethods":["embedContent"]}]})
    def do_POST(self):
        b = self.body()
        if self.fail(): return
        m = re.match(r"/v1beta/models/([^:]+):generateContent", self.path)
        model = m.group(1) if m else ""
        record("gemini", self.path, dict(b, _model=model, _key_in_url=("key=" in self.path)))
        if model not in ("gemini-2.5-flash","gemini-2.5-pro"):
            return self.send_obj(404, {"error":{"code":404,"message":"models/%s is not found for API version v1beta" % model,"status":"NOT_FOUND"}})
        self.send_obj(200, {"candidates":[{"content":{"parts":[{"text": reply_json(b["contents"][-1]["parts"][0]["text"])}]}}]})

class Ollama(Base):
    def do_GET(self): self.send_obj(200, {"models":[{"name":"llama3.1:latest"}]})
    def do_POST(self):
        b = self.body(); record("ollama", self.path, b)
        if b.get("model") != "llama3.1":
            return self.send_obj(404, {"error":"model '%s' not found" % b.get("model")})
        self.send_obj(200, {"message":{"role":"assistant","content": reply_json(b["messages"][-1]["content"])}})

for port, cls in ((18081, Anthropic), (18082, Gemini), (18083, Ollama)):
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), cls).serve_forever, daemon=True).start()
threading.Event().wait()
