"""Connecting Google: runs the real script against a stand-in gog and browser."""

import http.server
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import threading
import urllib.parse

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "devops/new-agent/google/google_connect.py"

# Behaves like gog: prints a link, listens on 127.0.0.1, exits once it hears the answer.
FAKE_GOG = '''#!{python}
import http.server, os, subprocess, sys, urllib.parse
if sys.argv[1:3] != ["auth", "add"]:
    sys.exit(1 if sys.argv[1] in os.environ.get("NO_ACCESS", "").split(",") else 0)
answer = {{}}
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        answer.update(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query))
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
server = http.server.HTTPServer(("127.0.0.1", 0), Page)
back = "http://127.0.0.1:%d/oauth2/callback" % server.server_port
link = "https://accounts.google.com/o/oauth2/auth?state=s&redirect_uri=" + urllib.parse.quote(back, safe="")
print(link, file=sys.stderr, flush=True)
subprocess.run(["open", link], check=False); subprocess.run(["xdg-open", link], check=False)
server.handle_request()
if "error" in answer:
    sys.exit("authorization error: " + answer["error"][0])
sys.exit(0 if answer.get("code") == ["secret-code"] else 3)
'''


class Browser(http.server.BaseHTTPRequestHandler):
    """A shared browser whose owner answers as soon as Google's page opens."""

    def do_PUT(self):
        self.do_GET()

    def do_GET(self):
        state = self.server.state
        path, _, query = self.path.partition("?")
        if path == "/json/new":
            url = urllib.parse.unquote(query)
            state["opened"].append(url)
            asked = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            if "redirect_uri" in asked:
                url = asked["redirect_uri"][0] + "?state=s&" + state["answer"]
            state["tabs"].append({"id": str(len(state["tabs"])), "url": url})
        elif path.startswith("/json/close/"):
            state["closed"].append(path.rsplit("/", 1)[1])
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(state["tabs"]).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def connect(tmp_path):
    gog = tmp_path / "gog"
    gog.write_text(FAKE_GOG.format(python=sys.executable))
    gog.chmod(0o755)
    wrong = tmp_path / "wrong-browser"
    for name in ("open", "xdg-open"):
        (tmp_path / name).write_text(f"#!/bin/sh\ntouch {wrong}\n")
        (tmp_path / name).chmod(0o755)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Browser)
    server.state = {"opened": [], "closed": [], "tabs": [], "answer": "code=secret-code"}
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def run(answer="code=secret-code", no_access=""):
        server.state["answer"] = answer
        env = {**os.environ, "GOOGLE_GOG": str(gog), "NO_ACCESS": no_access,
               "GOOGLE_CDP": f"http://127.0.0.1:{server.server_port}", "PATH": f"{tmp_path}:{os.environ['PATH']}"}
        done = subprocess.run([sys.executable, str(SCRIPT), "owner@example.com"], env=env,
                              capture_output=True, text=True, timeout=60)
        assert not wrong.exists(), "the link also opened in the machine's own browser"
        assert "secret-code" not in done.stdout + done.stderr
        assert "accounts.google.com" not in done.stdout + done.stderr
        return done, server.state

    yield run
    server.shutdown()


def test_approval_in_a_browser_that_cannot_reach_gog_still_connects(connect):
    done, state = connect()
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith("CONNECTED")
    assert "login_hint=owner%40example.com" in state["opened"][0]
    assert state["closed"] == ["0"], "the tab whose address holds the code must be closed"


def test_cancel_is_reported_as_cancel(connect):
    done, state = connect(answer="error=access_denied")
    assert done.returncode and "pressed Cancel" in done.stderr
    assert "Connected" not in urllib.parse.unquote(state["opened"][-1])


def test_an_unticked_box_is_named(connect):
    done, _ = connect(no_access="gmail")
    assert done.returncode and "PARTLY CONNECTED: no access to gmail" in done.stderr


def helper():
    module = importlib.util.spec_from_file_location("gworkspace", ROOT / "skills/google-docs/scripts/gworkspace.py")
    loaded = importlib.util.module_from_spec(module)
    module.loader.exec_module(loaded)
    return loaded


def test_docs_helper_uses_gogs_token_when_the_client_secret_is_in_its_keyring(tmp_path, monkeypatch):
    gog = tmp_path / "gog"
    gog.write_text('''#!/bin/sh
case "$*" in
  *"auth list"*) echo "owner@example.com" ;;
  *"drive ls"*) touch "$HOME/refreshed" ;;
  *"tokens export"*)
    while [ "$1" != --output ]; do shift; done
    [ -e "$HOME/refreshed" ] && new=', "access_token": "fresh"'
    echo "{\\"refresh_token\\": \\"r\\"$new}" > "$2" ;;
esac
''')
    gog.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    for name in ("GOOGLE_REFRESH_TOKEN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOG_HOME", "GOG_CLIENT"):
        monkeypatch.delenv(name, raising=False)
    import types
    assert helper().access_token(types.SimpleNamespace(gog_account="owner@example.com")) == "fresh"
    # A token someone supplied by hand must never be swapped for gog's account.
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "by-hand")
    with pytest.raises(SystemExit, match="missing_credentials"):
        helper().access_token(types.SimpleNamespace(gog_account="owner@example.com"))


def test_the_three_copies_of_the_docs_helper_match():
    copies = {(ROOT / f"skills/google-{n}/scripts/gworkspace.py").read_bytes() for n in ("docs", "sheets", "slides")}
    assert len(copies) == 1
