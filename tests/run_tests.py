"""Runs Margret's tests against fake Anthropic, Gemini and Ollama servers (no keys, no internet needed).

    python tests/run_tests.py

Needs:  pip install flask requests          (API tests)
        pip install playwright && playwright install chromium     (browser tests, optional)
These fake servers copy the documented request/response shapes. They do NOT replace one live test
with your own real keys, which you should still do once (README, "Check it with real keys").
"""
import os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.path.join(HERE, "_work"); os.makedirs(WORK, exist_ok=True)
rec = os.path.join(WORK, "mock_requests.jsonl")
mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_providers.py"), rec], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.5)
code = 0
try:
    code |= subprocess.call([sys.executable, os.path.join(HERE, "test_api.py")])
    try:
        import playwright  # noqa: F401
        code |= subprocess.call([sys.executable, os.path.join(HERE, "test_ui.py")])
    except ImportError:
        print("\nSkipping browser tests (playwright is not installed).")
finally:
    mock.terminate()
sys.exit(code)
