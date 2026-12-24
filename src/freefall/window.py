"""The Ocean window on Windows (`freefall window`): one page in an app window
instead of the text prompt of the Start menu launcher.

The page is served from this computer to this computer only. A small HTTP
server on 127.0.0.1 (a free port, a fresh token per launch) hands it out and
does what the page asks: run a task with the Windows client, record a spoken
request, pick the model, save an API key, download a local model or a speech
model. Everything it does is what the launcher's typed commands already did;
the functions are the same ones (model_pick, winkeys, local_models,
speech_pick).

What keeps it to this computer and this user:
- it listens on 127.0.0.1 only;
- every request must carry the launch's token (a header for the page's own
  calls, the query for the page itself), compared in constant time;
- the Host header must be this server's own address, so a web page that
  points a name at 127.0.0.1 gets nothing;
- an API key goes in, is saved in Windows Credential Manager, and never
  comes back out.

The window runs dry-run and background (one app) tasks. Drive needs its typed
consent on every run and stays in the text launcher."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TASK_SECONDS = 300
MAX_BODY = 16_384
MAX_TEXT = 4_000
# The page asks for the state every second. A window that was closed without
# saying so (a crash) is noticed after this long; a hidden page's timers can
# be held back to one a minute.
QUIET_LIMIT_S = 180.0
MODES = ("dry-run", "background")
TALK_PIPE_ENV = "FREEFALL_TALK_PIPE"


class Refused(Exception):
    """A request the window does not do, in words for the page."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def client_args(client: str, mode: str, app: str, text: str | None) -> list[str]:
    """The Windows client's command line for one task. `text` None: a spoken
    request. --yes: the window shows who gets the screen next to the Send
    button, so the client does not ask again in a terminal nobody sees."""
    if mode not in MODES:
        raise Refused("The window runs dry-run and background tasks. Drive stays in the text window.")
    args = [client, "--seconds", str(TASK_SECONDS), "--yes"]
    if mode == "background":
        app = (app or "").strip()
        if not app or any(c in app for c in '"\r\n') or len(app) > 100:
            raise Refused("Background mode acts inside one app: type its name, for example notepad.")
        args += ["--mode", "background", "--private", app]
    if text is None:
        return args + ["--talk"]
    text = text.strip()
    if not text:
        raise Refused("Type what Ocean should do.")
    if len(text) > MAX_TEXT:
        raise Refused(f"That request is too long (over {MAX_TEXT} characters).")
    # The client takes the request as one argument; a leading dash would read as a flag.
    return args + ["--text", text if not text.startswith("-") else " " + text]


@dataclass
class Run:
    """One client process and what it printed."""

    kind: str  # "task" | "talk"
    proc: subprocess.Popen
    lines: list[str] = field(default_factory=list)
    recording: bool = False
    code: int | None = None


@dataclass
class Job:
    """One download (a local model or a speech model) and its progress."""

    name: str
    lines: list[str] = field(default_factory=list)
    running: bool = True
    error: str = ""


class Window:
    """What the page can ask for. Everything outside this process is a
    parameter, so tests run it without Windows, a brain or a network."""

    def __init__(
        self,
        cfg,
        client: str,
        *,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        keys=None,
        environ=None,
        token: str | None = None,
    ):
        self.cfg = cfg
        self.client = client
        self.popen = popen
        self.keys = keys
        self.environ = os.environ if environ is None else environ
        self.token = token or secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.run: Run | None = None
        self.job: Job | None = None
        self.last_seen = time.monotonic()
        self.bye_at: float | None = None
        self.registry: dict[str, tuple[float, tuple[str, float | None]]] = {}  # tag -> (asked at, answer)
        self.closed = threading.Event()

    # ------------------------------------------------------------- the model
    def current(self):
        from . import model_pick

        return model_pick.Watcher(self.cfg, model_pick.launch_named()).current()

    def models(self) -> dict:
        from . import model_pick

        cfg = self.current()
        rows, notes = model_pick.choices(cfg)
        return {
            "current": cfg.provider,
            "rows": [
                {
                    "spec": r.spec,
                    "where": r.where,
                    "note": r.note,
                    "usable": r.usable,
                    "current": r.spec == cfg.provider,
                }
                for r in rows
            ],
            "notes": notes,
        }

    def where(self) -> tuple[str, str]:
        """(the model, who gets the screen) for the line next to Send."""
        from . import model_pick

        cfg = self.current()
        vendor = cfg.provider.split(":", 1)[0]
        if vendor == "ollama":
            return cfg.provider, "this computer"
        if vendor == "fake":
            return cfg.provider, "nowhere"
        return cfg.provider, model_pick.COMPANIES.get(vendor, vendor)

    def pick(self, spec: str) -> dict:
        from . import model_pick

        try:
            spec = model_pick.check(spec, self.cfg)
        except model_pick.PickError as exc:
            raise Refused(str(exc)) from None
        row = next((r for r in model_pick.choices(self.current())[0] if r.spec == spec), None)
        if row is not None and not row.usable:
            raise Refused(f"{spec} {row.note}. Pick a model that takes images.")
        model_pick.write(self.cfg, spec)
        return {"current": spec}

    # ------------------------------------------------------------------ keys
    def key_rows(self) -> list[dict]:
        from .cli import _key_rows

        if self.keys is None:
            raise Refused("API keys are saved in Windows Credential Manager, so this works on Windows only.")
        return [{"name": n, "state": s, "saved": s == "saved"} for n, _env, s in _key_rows(self.keys, self.environ)]

    def _provider(self, name: str) -> tuple[str, str]:
        from .cli import _key_provider

        found = _key_provider(name) if not (name or "").strip().isdigit() else None
        if found is None or self.keys is None:
            raise Refused("Unknown provider.")
        return found

    def save_key(self, provider: str, value: str) -> list[dict]:
        from . import winkeys
        from .cli import _saved_keys

        name, env = self._provider(provider)
        try:
            self.keys.write(env, winkeys.clean(value))
        except winkeys.KeyStoreError as exc:
            raise Refused(f"{exc}. Nothing changed.") from None
        _saved_keys(self.cfg, self.keys).apply()  # the model list below sees it at once
        return self.key_rows()

    def delete_key(self, provider: str) -> list[dict]:
        from . import winkeys
        from .cli import _saved_keys

        name, env = self._provider(provider)
        try:
            self.keys.delete(env)
        except winkeys.KeyStoreError as exc:
            raise Refused(str(exc)) from None
        _saved_keys(self.cfg, self.keys).apply()
        return self.key_rows()

    # ------------------------------------------------------------- downloads
    def local(self) -> dict:
        from . import local_models, model_pick

        found = model_pick.ollama_models(self.cfg)
        pulled = None if found is None else {name for name, _ in found}
        total = local_models.total_memory_gb()
        return {
            "ollama": found is not None,
            "memory_gb": total,
            "date": local_models.CATALOG_DATE,
            "rows": [
                {
                    "tag": r.entry.tag,
                    "family": r.entry.family,
                    "note": r.entry.note,
                    "download_gb": round(r.download_gb, 1),
                    "need_gb": r.need_gb,
                    "fit": r.fit,
                    "state": r.state,
                    "pulled": r.pulled,
                }
                for r in local_models.rows(pulled, total, self._registry)
            ],
        }

    def _registry(self, tag: str) -> tuple[str, float | None]:
        """Ollama's registry about one tag, asked at most every ten minutes:
        the tab is opened again after every download."""
        from . import local_models

        now = time.monotonic()
        at, answer = self.registry.get(tag, (0.0, ("unknown", None)))
        if answer[0] == "unknown" or now - at > 600:
            answer = local_models.check(tag)
            self.registry[tag] = (now, answer)
        return answer

    def speech(self) -> dict:
        from . import speech_pick

        problem = speech_pick.runtime_problem()
        return {
            "problem": problem or "",
            "rows": [
                {"spec": r.spec, "megabytes": r.megabytes, "ready": r.ready, "note": r.note} for r in speech_pick.rows()
            ],
        }

    def _start_job(self, name: str, work: Callable[[Job], None]) -> dict:
        with self.lock:
            if self.job is not None and self.job.running:
                raise Refused(f"{self.job.name} is still downloading.", 409)
            job = self.job = Job(name)

        def body() -> None:
            try:
                work(job)
            except Exception as exc:  # the page shows it; the thread must not die silently
                job.error = str(exc) or type(exc).__name__
            finally:
                job.running = False

        threading.Thread(target=body, daemon=True).start()
        return {"job": name}

    def pull_local(self, tag: str) -> dict:
        from . import local_models

        tag = (tag or "").strip()
        if not tag or len(tag) > 120 or any(c.isspace() for c in tag):
            raise Refused("Unknown model.")

        def work(job: Job) -> None:
            for line in local_models.progress_lines(local_models.pull(self.cfg, tag)):
                job.lines.append(line.strip())

        return self._start_job(tag, work)

    def install_speech(self, spec: str) -> dict:
        from .audio import local_speech

        if spec not in local_speech.MODELS:
            raise Refused("Unknown speech model.")

        def work(job: Job) -> None:
            shown = -1

            def progress(p: float) -> None:
                nonlocal shown
                if int(p * 100) > shown:
                    shown = int(p * 100)
                    job.lines.append(f"{shown}%")

            local_speech.install(spec, progress)

        return self._start_job(spec, work)

    # ----------------------------------------------------------------- tasks
    def _start(self, kind: str, mode: str, app: str, text: str | None) -> dict:
        args = client_args(self.client, mode, app, text)
        with self.lock:
            if self.run is not None and self.run.code is None:
                raise Refused("A task is still running. Stop it first, or press Esc twice.", 409)
            env = dict(self.environ)
            if kind == "talk":
                env[TALK_PIPE_ENV] = "1"
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = self.popen(
                    args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env=env,
                    creationflags=flags,
                )
            except OSError as exc:
                raise Refused(f"The Windows client could not start: {exc.strerror or exc}", 500) from None
            run = self.run = Run(kind, proc)
        threading.Thread(target=self._read, args=(run,), daemon=True).start()
        return {"started": kind}

    def _read(self, run: Run) -> None:
        out = run.proc.stdout
        for raw in iter(out.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if run.kind == "talk" and line.startswith("Listening"):
                run.recording = True
            elif line.startswith("recorded "):
                run.recording = False
            run.lines.append(line)
        run.recording = False
        run.code = run.proc.wait()

    def task(self, text: str, mode: str, app: str) -> dict:
        return self._start("task", mode, app, text)

    def talk(self, mode: str, app: str) -> dict:
        return self._start("talk", mode, app, None)

    def end_talk(self) -> dict:
        """The recording is over: the client waits for a line on its stdin."""
        run = self.run
        if run is None or run.kind != "talk" or run.code is not None:
            raise Refused("Nothing is being recorded.", 409)
        try:
            run.proc.stdin.write(b"\n")
            run.proc.stdin.flush()
        except (OSError, ValueError):
            pass  # the client already ended; its lines say why
        return {"ended": True}

    def stop(self) -> dict:
        run = self.run
        if run is not None and run.code is None:
            run.proc.terminate()
        return {"stopped": True}

    def state(self, since: int) -> dict:
        self.last_seen = time.monotonic()
        run, job = self.run, self.job
        model, where = self.where()
        return {
            "model": model,
            "where": where,
            "running": run is not None and run.code is None,
            "kind": run.kind if run else None,
            "recording": bool(run and run.recording),
            "code": run.code if run else None,
            "total": len(run.lines) if run else 0,
            "lines": run.lines[max(0, since) :] if run else [],
            "job": None
            if job is None
            else {"name": job.name, "running": job.running, "error": job.error, "line": (job.lines or [""])[-1]},
        }

    def bye(self) -> None:
        """The page is going away. A reload says so too, and asks for the
        state again right after: `gone` tells the two apart."""
        self.bye_at = time.monotonic()

    def gone(self, now: float, grace: float = 3.0) -> bool:
        return self.bye_at is not None and now - self.bye_at > grace and self.last_seen < self.bye_at

    def close(self) -> None:
        self.stop()
        self.closed.set()

    # ------------------------------------------------------------------ http
    def handle(self, method: str, path: str, body: dict) -> dict | list:
        routes: dict[tuple[str, str], Callable[[], dict | list]] = {
            ("GET", "/api/state"): lambda: self.state(int(body.get("from", 0) or 0)),
            ("GET", "/api/models"): self.models,
            ("GET", "/api/keys"): self.key_rows,
            ("GET", "/api/local"): self.local,
            ("GET", "/api/speech"): self.speech,
            ("POST", "/api/task"): lambda: self.task(
                str(body.get("text", "")), str(body.get("mode", "")), str(body.get("app", ""))
            ),
            ("POST", "/api/talk"): lambda: self.talk(str(body.get("mode", "")), str(body.get("app", ""))),
            ("POST", "/api/talk/stop"): self.end_talk,
            ("POST", "/api/stop"): self.stop,
            ("POST", "/api/model"): lambda: self.pick(str(body.get("spec", ""))),
            ("POST", "/api/keys"): lambda: self.save_key(str(body.get("provider", "")), str(body.get("key", ""))),
            ("POST", "/api/keys/delete"): lambda: self.delete_key(str(body.get("provider", ""))),
            ("POST", "/api/local/pull"): lambda: self.pull_local(str(body.get("tag", ""))),
            ("POST", "/api/speech/install"): lambda: self.install_speech(str(body.get("spec", ""))),
        }
        route = routes.get((method, path))
        if route is None:
            raise Refused("Not found.", 404)
        return route()


def handler(window: Window, hosts: Callable[[], set[str]]):
    """The request handler for one window. `hosts`: the Host values that are
    this server (known once it has its port)."""
    from .window_page import PAGE

    class Handler(BaseHTTPRequestHandler):
        server_version = "Ocean"
        sys_version = ""

        def log_message(self, *args) -> None:  # nothing about requests is written anywhere
            pass

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, value) -> None:
            self._send(status, json.dumps(value).encode(), "application/json")

        def _allowed(self, query: dict) -> bool:
            if self.headers.get("Host", "") not in hosts():
                return False
            given = self.headers.get("X-Ocean-Token") or (query.get("t") or [""])[0]
            return hmac.compare_digest(given.encode(), window.token.encode())

        def _serve(self, method: str) -> None:
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            if not self._allowed(query):
                self._json(
                    403, {"error": "This page belongs to another launch of Ocean. Close it and open Ocean again."}
                )
                return
            if method == "GET" and url.path == "/":
                self._send(200, PAGE.replace("__TOKEN__", window.token).encode(), "text/html; charset=utf-8")
                return
            if method == "POST" and url.path == "/api/bye":
                window.bye()
                self._json(200, {})
                return
            body: dict = {k: v[0] for k, v in query.items() if k != "t"}
            if method == "POST":
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if not 0 <= length <= MAX_BODY:
                    self._json(413, {"error": "Too long."})
                    return
                try:
                    parsed = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    parsed = None
                if not isinstance(parsed, dict):
                    self._json(400, {"error": "Not understood."})
                    return
                body = parsed
            try:
                self._json(200, window.handle(method, url.path, body))
            except Refused as exc:
                self._json(exc.status, {"error": str(exc)})
            except Exception as exc:  # one bad request must not close the window
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

        def do_GET(self) -> None:
            self._serve("GET")

        def do_POST(self) -> None:
            self._serve("POST")

    return Handler


def edge_paths(environ) -> list[Path]:
    """Where Microsoft Edge is installed (every Windows 11 has it)."""
    tail = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
    roots = [environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    return [Path(r) / tail for r in roots if r]


def open_window(url: str, profile: Path, environ=None, popen=subprocess.Popen) -> subprocess.Popen | None:
    """Open `url` as an app window (no address bar or tabs) in Edge, with a
    profile of its own so closing the window ends that Edge. None: no Edge;
    the caller opens the default browser."""
    environ = os.environ if environ is None else environ
    for exe in edge_paths(environ):
        if exe.is_file():
            profile.mkdir(parents=True, exist_ok=True)
            return popen(
                [
                    str(exe),
                    f"--app={url}",
                    f"--user-data-dir={profile}",
                    "--window-size=1040,780",
                    # A new profile gets every extension other programs install for
                    # the whole computer, and each opens its welcome page in a window
                    # of its own. The Ocean window needs none of them.
                    "--disable-extensions",
                    "--disable-sync",
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
            )
    return None


# The page asks for the state every second; one that was hidden for minutes
# is held back to once a minute.
EXITED_QUIET_LIMIT_S = 75.0


def quiet_limit(browser) -> float:
    """How long the page may stay silent before the window counts as closed.
    The Edge process this launcher started ending is not that sign by itself:
    Edge often hands the window to another of its processes and exits at
    once, with the window open. It only shortens the wait."""
    if browser is not None and browser.poll() is not None:
        return EXITED_QUIET_LIMIT_S
    return QUIET_LIMIT_S


def serve(window: Window, opener: Callable[[str], subprocess.Popen | None] | None = None, say=print) -> int:
    """Serve the page until the window is closed. Returns the exit code of
    `freefall window`: 0 after a normal close."""
    hosts: set[str] = set()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler(window, lambda: hosts))
    server.daemon_threads = True
    port = server.server_address[1]
    hosts.update({f"127.0.0.1:{port}", f"localhost:{port}"})
    url = f"http://127.0.0.1:{port}/?t={window.token}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        browser = opener(url) if opener is not None else None
        if opener is None or browser is None:
            if opener is not None:
                import webbrowser

                webbrowser.open(url)
            say("The Ocean window is open in your browser. Close this window to stop Ocean.")
            say(url if opener is None else "")
        window.last_seen = time.monotonic()
        while not window.closed.wait(0.5):
            now = time.monotonic()
            if window.gone(now) or now - window.last_seen > quiet_limit(browser):
                break
    except KeyboardInterrupt:
        pass  # Ctrl+C in the launcher's console closes the window like its X does
    finally:
        window.close()
        server.shutdown()
        server.server_close()
    return 0


def main(cfg, client: str, no_open: bool = False) -> int:
    from . import winkeys

    if not Path(client).is_file():
        print(f"error: the Windows client is missing: {client}", file=sys.stderr)
        return 2
    try:
        keys = winkeys.store()
    except Exception:
        keys = None
    window = Window(cfg, client, keys=keys)
    profile = Path(cfg.data_dir).expanduser() / "window-profile"
    return serve(window, None if no_open else (lambda url: open_window(url, profile)))
