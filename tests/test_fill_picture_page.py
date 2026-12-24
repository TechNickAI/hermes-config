"""Filling in the picture page: it helps a new owner and never overwrites what they typed."""

import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "skills/getting-started/scripts/fill_picture_page.py"


@pytest.fixture
def page():
    state = {"name": "Agent", "brief": {}, "images": []}

    class Page(http.server.BaseHTTPRequestHandler):
        def reply(self):
            body = json.dumps(state).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.reply()

        def do_PUT(self):
            brief = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["name"] = brief.pop("name")
            state["brief"] = brief
            self.reply()

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield state, f"http://127.0.0.1:{server.server_port}/guest/private-token/"
    server.shutdown()


def fill(tmp_path, link):
    (tmp_path / "onboarding").mkdir()
    (tmp_path / "onboarding/host.md").write_text(f"Picture link: {link}\n")
    (tmp_path / "SOUL.md").write_text("Shared text\n\n# Scout\n\nYou are Scout.\n")
    # The script accepts https links only, so the test copy is told to accept the local page.
    copy = tmp_path / "fill.py"
    copy.write_text(SCRIPT.read_text().replace("(https://", "(http://"))
    return subprocess.run([sys.executable, str(copy), "--purpose", "Plans trips", "--vibe", "dry, kind"],
                          env={**os.environ, "HERMES_HOME": str(tmp_path)}, capture_output=True, text=True, check=False)


def test_blank_page_is_filled_in(tmp_path, page):
    state, link = page
    done = fill(tmp_path, link)
    assert done.returncode == 0, done.stderr
    assert state["name"] == "Scout"
    assert state["brief"] == {"purpose": "Plans trips", "vibe": "dry, kind", "colors": "", "kind": "surprise"}
    assert "private-token" not in done.stdout + done.stderr


@pytest.mark.parametrize("started", [{"brief": {"purpose": "Mine"}}, {"images": [{"id": "one"}]}])
def test_an_owners_own_start_is_kept(tmp_path, page, started):
    state, link = page
    state.update(started)
    before = json.dumps(state)
    assert fill(tmp_path, link).returncode == 0
    assert json.dumps(state) == before
