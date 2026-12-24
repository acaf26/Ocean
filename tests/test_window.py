"""The Ocean window (window.py): what the page may ask for, and who may ask."""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from freefall import model_pick, window
from freefall.config import load_config


class FakeProc:
    def __init__(self, lines: list[str], code: int = 0):
        self.stdout = io.BytesIO("".join(line + "\n" for line in lines).encode())
        self.stdin = io.BytesIO()
        self.code = code
        self.terminated = False

    def wait(self):
        return self.code

    def terminate(self):
        self.terminated = True


class FakeKeys:
    def __init__(self):
        self.saved: dict[str, str] = {}

    def read(self, env):
        return self.saved.get(env)

    def write(self, env, value):
        self.saved[env] = value

    def delete(self, env):
        return self.saved.pop(env, None) is not None


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    for name in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(model_pick, "ollama_models", lambda cfg: None)
    return load_config(None, {"provider": "fake:demo"})


def make(cfg, lines=("say: done",), code=0, environ=None):
    calls = []

    def popen(args, **kw):
        proc = FakeProc(list(lines), code)
        calls.append((args, kw, proc))
        return proc

    w = window.Window(cfg, "client.exe", popen=popen, keys=FakeKeys(), environ=environ if environ is not None else {})
    return w, calls


def wait_done(w):
    for _ in range(200):
        if w.run is not None and w.run.code is not None:
            return
        threading.Event().wait(0.01)
    raise AssertionError("the run did not end")


def test_a_typed_task_runs_the_client_once_in_dry_run_and_its_lines_come_back(cfg):
    w, calls = make(cfg, ["c_1 ok=true", "say: done"])
    w.task("open notepad", "dry-run", "")
    wait_done(w)
    args = calls[0][0]
    assert args == ["client.exe", "--seconds", "300", "--yes", "--text", "open notepad"]
    state = w.state(0)
    assert state["lines"] == ["c_1 ok=true", "say: done"] and state["running"] is False and state["code"] == 0
    assert w.state(1)["lines"] == ["say: done"]


def test_background_needs_one_app_and_drive_is_refused(cfg):
    w, calls = make(cfg)
    with pytest.raises(window.Refused):
        w.task("x", "background", "")
    with pytest.raises(window.Refused):
        w.task("x", "background", 'a" --mode drive')
    with pytest.raises(window.Refused):
        w.task("x", "drive", "")
    assert calls == []
    w.task("x", "background", "notepad")
    assert calls[0][0][4:8] == ["--mode", "background", "--private", "notepad"]


def test_a_request_cannot_become_a_flag_and_an_empty_one_is_refused(cfg):
    assert window.client_args("c", "dry-run", "", "--mode drive")[-1] == " --mode drive"
    with pytest.raises(window.Refused):
        window.client_args("c", "dry-run", "", "   ")
    with pytest.raises(window.Refused):
        window.client_args("c", "dry-run", "", "x" * 5000)


def test_a_second_task_waits_for_the_first(cfg):
    w, _ = make(cfg)
    gate = threading.Event()

    class Slow(FakeProc):
        def wait(self):
            gate.wait(2)
            return 0

    w.popen = lambda args, **kw: Slow(["say: one"])
    w.task("one", "dry-run", "")
    with pytest.raises(window.Refused) as refused:
        w.task("two", "dry-run", "")
    assert refused.value.status == 409
    gate.set()


def test_talk_records_until_the_page_ends_it_with_a_line(cfg):
    w, calls = make(cfg, ["Listening. Say what you want done, then press Enter.", "recorded 2.0 s", "say: ok"])
    w.talk("dry-run", "")
    wait_done(w)
    args, kw, proc = calls[0]
    assert args[-1] == "--talk" and "--text" not in args
    assert kw["env"][window.TALK_PIPE_ENV] == "1"
    with pytest.raises(window.Refused):
        w.end_talk()  # already over
    w.run.code = None
    w.end_talk()
    assert proc.stdin.getvalue() == b"\n"


def test_a_typed_task_does_not_get_the_talk_pipe(cfg):
    w, calls = make(cfg)
    w.task("x", "dry-run", "")
    assert window.TALK_PIPE_ENV not in calls[0][1]["env"]


def test_stop_ends_the_running_client(cfg):
    w, calls = make(cfg)
    w.task("x", "dry-run", "")
    w.run.code = None
    w.stop()
    assert calls[0][2].terminated


def test_a_key_is_saved_and_never_comes_back(cfg):
    w, _ = make(cfg)
    rows = w.save_key("OpenAI", "  sk-test-made-up  ")
    assert w.keys.saved == {"OPENAI_API_KEY": "sk-test-made-up"}
    assert "sk-test-made-up" not in json.dumps(rows)
    assert next(r for r in rows if r["name"] == "OpenAI")["saved"] is True
    rows = w.delete_key("OpenAI")
    assert w.keys.saved == {} and not any(r["saved"] for r in rows)
    with pytest.raises(window.Refused):
        w.save_key("nobody", "x")
    with pytest.raises(window.Refused):
        w.save_key("1", "x")


def test_picking_a_model_writes_the_pick_and_the_line_by_send_says_where_the_screen_goes(cfg):
    w, _ = make(cfg)
    assert w.where() == ("fake:demo", "nowhere")
    with pytest.raises(window.Refused):
        w.pick("not a model")
    listed = w.models()
    assert listed["current"] == "fake:demo" and listed["rows"][0]["current"]


def test_one_download_at_a_time_and_its_error_is_kept(cfg):
    w, _ = make(cfg)
    gate = threading.Event()

    def slow(job):
        gate.wait(2)
        raise RuntimeError("disk full")

    w._start_job("gemma4:e4b", slow)
    with pytest.raises(window.Refused):
        w._start_job("other", lambda job: None)
    gate.set()
    for _ in range(200):
        if not w.job.running:
            break
        threading.Event().wait(0.01)
    assert w.state(0)["job"] == {"name": "gemma4:e4b", "running": False, "error": "disk full", "line": ""}
    with pytest.raises(window.Refused):
        w.install_speech("whisper:nope")
    with pytest.raises(window.Refused):
        w.pull_local("a b")


def test_a_closed_page_is_told_from_a_reload(cfg):
    w, _ = make(cfg)
    w.last_seen = 10.0
    w.bye_at = 11.0
    assert not w.gone(12.0)  # still inside the grace
    assert w.gone(15.0)
    w.last_seen = 11.5  # the page asked again: it was a reload
    assert not w.gone(15.0)


@pytest.fixture
def served(cfg):
    w, _ = make(cfg)
    w.token = "the-token"
    hosts: set[str] = set()
    server = ThreadingHTTPServer(("127.0.0.1", 0), window.handler(w, lambda: hosts))
    port = server.server_address[1]
    hosts.add(f"127.0.0.1:{port}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield w, f"http://127.0.0.1:{port}"
    server.shutdown()
    server.server_close()


def fetch(url, token=None, host=None, body=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode())
    if token:
        req.add_header("X-Ocean-Token", token)
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def test_only_this_launch_and_this_address_are_served(served):
    w, base = served
    assert fetch(base + "/")[0] == 403
    assert fetch(base + "/?t=wrong")[0] == 403
    assert fetch(base + "/api/state", token="the-token", host="evil.example")[0] == 403
    assert fetch(base + "/api/stop", body={})[0] == 403
    status, page, headers = fetch(base + "/?t=the-token")
    assert status == 200 and "the-token" in page and "__TOKEN__" not in page
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert headers["Cache-Control"] == "no-store"
    status, body, _ = fetch(base + "/api/state?from=0", token="the-token")
    assert status == 200 and json.loads(body)["model"] == "fake:demo"
    assert fetch(base + "/api/nope", token="the-token")[0] == 404
    status, body, _ = fetch(base + "/api/task", token="the-token", body={"text": "", "mode": "dry-run"})
    assert status == 400 and "Type what Ocean should do" in body


def test_the_page_fetches_nothing_from_outside():
    from freefall.window_page import PAGE

    for needle in ("http://", "https://", "src=", "@import", "url("):
        assert needle not in PAGE, needle


def test_edge_is_opened_as_an_app_window_with_its_own_profile(tmp_path):
    edge = tmp_path / "pf" / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.write_text("")
    seen = []
    window.open_window(
        "http://127.0.0.1:1/?t=x", tmp_path / "profile", {"ProgramFiles": str(tmp_path / "pf")}, seen.append
    )
    assert seen[0][0] == str(edge) and seen[0][1] == "--app=http://127.0.0.1:1/?t=x"
    assert f"--user-data-dir={tmp_path / 'profile'}" in seen[0]
    assert "--disable-extensions" in seen[0] and "--no-first-run" in seen[0]
    assert window.open_window("u", tmp_path / "p2", {}, seen.append) is None


def test_edge_handing_the_window_to_another_process_does_not_close_ocean(cfg):
    class Exited:
        def poll(self):
            return 0

    class Running:
        def poll(self):
            return None

    # The process that was started ended, but the page still asks: stay open.
    assert window.quiet_limit(Exited()) == window.EXITED_QUIET_LIMIT_S > 60
    assert window.quiet_limit(Running()) == window.quiet_limit(None) == window.QUIET_LIMIT_S

    w, _ = make(cfg)
    w.token = "t"
    seen = {}

    def opener(url):
        seen["url"] = url
        return Exited()

    done = threading.Event()
    threading.Thread(target=lambda: (window.serve(w, opener, say=lambda *_: None), done.set()), daemon=True).start()
    for _ in range(200):
        if "url" in seen:
            break
        threading.Event().wait(0.01)
    threading.Event().wait(1.2)  # longer than one turn of the serve loop
    base = seen["url"].split("/?")[0]
    assert fetch(base + "/api/state?from=0", token="t")[0] == 200
    assert not done.is_set()
    w.close()
    assert done.wait(3)


def test_answers_are_read_aloud_only_by_a_voice_on_this_computer():
    from freefall.window_page import PAGE

    # Edge's online voices send the text to Microsoft: only local ones count.
    assert "getVoices() : []).filter((v) => v.localService)" in PAGE
    assert PAGE.count("speechSynthesis.speak(") == 1
