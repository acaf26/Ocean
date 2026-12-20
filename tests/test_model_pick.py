"""The model picker of the clients without a Settings window (Windows, Linux).

`freefall model` lists what this computer can use and saves the choice in
the data folder; a running brain uses it for the next session, and the
earlier tasks of the Freefall that started the brain go to the new model as
context (`serve --keep-conversation`).

No network, model or OS input: a fake Ollama (httpx.MockTransport), real
WebSocket frames against fake planners.
"""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from websockets.exceptions import ConnectionClosed

from freefall import cli, first_model, model_pick
from freefall.config import Config
from freefall.providers.fake import FakeProvider
from freefall.server import Hub
from freefall.server.session import HISTORY_END, HISTORY_START, HISTORY_TTL_S
from brain_host import as_brain_host
from test_server import ack, frame, send, until
from ws_test_server import APP_OWNER_TOKEN, owner_fields, socket_dir, ws_connection

KEYS = ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    for name in (*KEYS, "OLLAMA_API_KEY", "FREEFALL_PROVIDER", "FREEFALL_OLLAMA_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    return Config(data_dir=str(tmp_path / "data"))


def ollama(models):
    """A fake Ollama: models = {name: capabilities, or None for an Ollama that does not say}."""

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n} for n in models]})
        if request.url.path == "/api/show":
            caps = models[json.loads(request.content)["model"]]
            return httpx.Response(200, json={} if caps is None else {"capabilities": caps})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_the_pick_is_saved_and_read_back_and_a_broken_file_is_no_pick(cfg):
    assert model_pick.read(cfg) is None
    p = model_pick.write(cfg, "ollama:gemma4:e4b")
    assert p.name == "model-pick.json" and p.parent.name == "data"
    assert json.loads(p.read_text()) == {"provider": "ollama:gemma4:e4b"}
    assert model_pick.read(cfg) == "ollama:gemma4:e4b"
    assert [f.name for f in p.parent.iterdir()] == ["model-pick.json"], "no temporary file is left"
    for junk in ("{", "[]", '{"provider": 7}', '{"provider": "  "}', '{"provider": "a\\nb"}', "x" * 5000):
        p.write_text(junk)
        assert model_pick.read(cfg) is None, junk
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"provider": "fake:demo"}).encode())
    assert model_pick.read(cfg) == "fake:demo", "a file saved by Windows PowerShell starts with a BOM"
    assert model_pick.clear(cfg) and not p.exists() and not model_pick.clear(cfg)


def test_a_pick_must_name_a_known_service_a_model_and_have_its_key(cfg, monkeypatch):
    assert model_pick.check(" Ollama:gemma4:e4b ", cfg) == "ollama:gemma4:e4b"
    assert model_pick.check("fake:demo", cfg) == "fake:demo"
    for bad, why in (("gemma4:e4b", "unknown service 'gemma4'"), ("ollama", "names no model"), ("", "service:model")):
        with pytest.raises(model_pick.PickError, match=why):
            model_pick.check(bad, cfg)
    with pytest.raises(model_pick.PickError, match="no key for openrouter: set OPENROUTER_API_KEY"):
        model_pick.check("openrouter:anthropic/claude-haiku-5.5", cfg)
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    assert model_pick.check("openrouter:anthropic/claude-haiku-5.5", cfg) == "openrouter:anthropic/claude-haiku-5.5"


def test_ollama_says_which_models_take_images_and_the_name_decides_for_an_old_ollama(cfg):
    pulled = {
        "gemma4:e4b": ["completion", "vision", "tools"],
        "llama3.2:3b": ["completion", "tools"],
        "llava:7b": None,  # an Ollama from before `capabilities`: the name decides
        "phi4:latest": None,
        "qwen3-vl:4b-instruct": ["completion"],  # Ollama's word wins over the name
    }
    assert model_pick.ollama_models(cfg, transport=ollama(pulled)) == [
        ("gemma4:e4b", True),
        ("llama3.2:3b", False),
        ("llava:7b", True),
        ("phi4:latest", False),
        ("qwen3-vl:4b-instruct", False),
    ]
    down = httpx.MockTransport(lambda request: (_ for _ in ()).throw(httpx.ConnectError("refused")))
    assert model_pick.ollama_models(cfg, transport=down) is None
    assert "gemma4" in first_model.VISION_HINTS
    assert first_model.vision_model(["phi4", "gemma4:e4b"]) == "gemma4:e4b"


def test_the_menu_lists_keyed_services_and_local_models_and_says_who_gets_the_screen(cfg, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    rows, notes = model_pick.choices(cfg, local=lambda _: [("gemma4:e4b", True), ("llama3.2:3b", False)])
    specs = [r.spec for r in rows]
    assert specs == [
        cfg.provider,  # the current model stays on the list even without its key
        f"openai:{first_model.default_model('openai')}",
        "ollama:gemma4:e4b",
        "ollama:llama3.2:3b",
        "fake:demo",
    ]
    assert [r.usable for r in rows] == [True, True, True, False, True]
    assert "OpenRouter: no key set (OPENROUTER_API_KEY)" in notes
    lines = model_pick.menu(cfg, rows, notes)
    assert lines[1].startswith(" * 1  ") and "screen goes to OpenRouter" in lines[1]
    assert "screen goes to OpenAI" in lines[2]
    assert "screen goes to this computer" in lines[3] and lines[3].startswith("   3  ollama:gemma4:e4b")
    assert "cannot see the screen" in lines[4]
    assert "nothing leaves this computer" in lines[5]
    assert all(line.isascii() for line in lines), "cmd.exe prints these"
    # No Ollama: how to get one, with the model to pull.
    _, notes = model_pick.choices(cfg, local=lambda _: None)
    assert any("ollama pull gemma4:e4b" in n for n in notes)
    # Ollama with nothing that sees: the same.
    _, notes = model_pick.choices(cfg, local=lambda _: [("llama3.2:3b", False)])
    assert any("ollama pull gemma4:e4b" in n for n in notes)
    # An Ollama on another machine is named: the screen goes there.
    monkeypatch.setenv("FREEFALL_OLLAMA_BASE_URL", "https://ollama.example.com/v1")
    rows, _ = model_pick.choices(cfg, local=lambda _: [("gemma4:e4b", True)])
    assert rows[2].where == "your Ollama server at https://ollama.example.com"


def test_an_answer_is_a_row_number_or_a_spec_and_enter_keeps_the_model(cfg):
    rows = [model_pick.Choice("a:b", "A"), model_pick.Choice("ollama:gemma4:e4b", "this computer")]
    assert model_pick.resolve("2", rows) == "ollama:gemma4:e4b"
    assert model_pick.resolve(' "ollama:llava" ', rows) == "ollama:llava"
    assert model_pick.resolve("  ", rows) is None
    for n in ("0", "3"):
        with pytest.raises(model_pick.PickError, match="1 to 2"):
            model_pick.resolve(n, rows)


def test_the_brain_uses_the_pick_for_the_next_session_and_a_launch_flag_wins(cfg, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    cfg.decider = "openai:gpt-6-luna"
    w = model_pick.Watcher(cfg)
    assert w.current() is cfg, "no pick: the brain's own config"
    model_pick.write(cfg, "ollama:gemma4:e4b")
    picked = w.current()
    assert picked.provider == "ollama:gemma4:e4b" and cfg.provider != picked.provider
    # A model on this computer keeps the safety check the user did not name on it too.
    assert picked.decider == "local" and cfg.decider == "openai:gpt-6-luna"
    assert any("offline 'local' checker" in n for n in picked.kept_local)
    assert w.current() is picked, "the file is read again only when it changed"
    # A hosted pick whose key is gone is not used, and the brain says why.
    model_pick.write(cfg, "anthropic:claude-haiku-5-5")
    assert w.current() is cfg and "no key for anthropic" in w.problem
    model_pick.clear(cfg)
    assert w.current() is cfg and w.problem == ""
    # --provider or FREEFALL_PROVIDER for this launch: the pick never replaces it.
    model_pick.write(cfg, "ollama:gemma4:e4b")
    assert model_pick.Watcher(cfg, model_pick.launch_named("openai:gpt-6-luna")).current() is cfg
    assert model_pick.launch_named(None, {}) == ""
    assert model_pick.launch_named(None, {"FREEFALL_PROVIDER": "fake:demo"}) == "FREEFALL_PROVIDER"


REAL_CHOICES = model_pick.choices


def run_model(cfg, monkeypatch, *argv, answer=None, local=None):
    """`freefall model ...` against `cfg`, with a fake Ollama."""
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)
    monkeypatch.setattr(model_pick, "choices", lambda c: REAL_CHOICES(c, local=lambda _: local))
    args = SimpleNamespace(action=argv[0] if argv else None, spec=argv[1] if len(argv) > 1 else None, config=None)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return answer

    return cli.cmd_model(args, ask=ask), asked


def test_freefall_model_lists_asks_and_saves_the_choice(cfg, monkeypatch, capsys):
    local = [("gemma4:e4b", True), ("llama3.2:3b", False)]
    code, asked = run_model(cfg, monkeypatch, answer="2", local=local)
    out = capsys.readouterr().out
    assert code == 0 and len(asked) == 1
    assert "Models Freefall can use now" in out
    assert "Model: ollama:gemma4:e4b. Nothing leaves this computer." in out
    assert "Earlier tasks in this Freefall window stay as context for the new model" in out
    assert model_pick.read(cfg) == "ollama:gemma4:e4b"
    # Enter keeps it; the menu now marks the picked model.
    code, _ = run_model(cfg, monkeypatch, answer="", local=local)
    out = capsys.readouterr().out
    assert code == 0 and "Model unchanged: ollama:gemma4:e4b" in out
    assert " * 1  ollama:gemma4:e4b" in out, "the old default has no key, so it left the list"
    # A model that cannot see the screen, a service without a key, a typo: refused, nothing saved.
    for answer, why in (
        ("2", "cannot see the screen"),
        ("openai:gpt-6-luna", "no key for openai"),
        ("nope", "unknown"),
    ):
        code, _ = run_model(cfg, monkeypatch, answer=answer, local=local)
        assert code == 1 and why in capsys.readouterr().err
        assert model_pick.read(cfg) == "ollama:gemma4:e4b"
    # Without the question: set, show, list, reset.
    assert run_model(cfg, monkeypatch, "set", "fake:demo", local=local)[0] == 0
    assert run_model(cfg, monkeypatch, "show", local=local) == (0, [])
    assert capsys.readouterr().out.strip().endswith("fake:demo")
    assert run_model(cfg, monkeypatch, "set", "1", local=local) == (0, [])
    assert model_pick.read(cfg) == "ollama:gemma4:e4b"
    assert run_model(cfg, monkeypatch, "list", local=local) == (0, [])
    assert run_model(cfg, monkeypatch, "set", local=local)[0] == 2
    assert run_model(cfg, monkeypatch, "reset", local=local)[0] == 0
    assert model_pick.read(cfg) is None
    # A launch that names its model: a pick would not be used, so none is saved.
    monkeypatch.setenv("FREEFALL_PROVIDER", "fake:demo")
    code, _ = run_model(cfg, monkeypatch, "set", "ollama:gemma4:e4b", local=local)
    assert code == 1 and "FREEFALL_PROVIDER" in capsys.readouterr().err
    assert model_pick.read(cfg) is None


def test_the_command_line_has_the_model_command_and_the_serve_flag():
    parser = cli.build_parser()
    assert parser.parse_args(["model", "set", "ollama:gemma4:e4b"]).spec == "ollama:gemma4:e4b"
    assert parser.parse_args(["model"]).action is None
    assert parser.parse_args(["serve", "--keep-conversation"]).keep_conversation is True
    assert parser.parse_args(["serve"]).keep_conversation is False


def planners(monkeypatch, seen):
    """One fake planner per spec: each records what it was sent, under its spec."""

    def get(spec, *_):
        class Planner(FakeProvider):
            async def stream(self, messages, *a, **kw):
                seen.append((spec, messages[-1].content))
                yield f'done "finished by {spec}"\n'

        return Planner()

    monkeypatch.setattr("freefall.server.session.get_provider", get)


async def one_task(hub, tmp, name, text, owner=True, mode="background"):
    """What the Windows client does for every task: a new session, one request."""
    before = set(hub.sessions)
    async with ws_connection(hub.websocket, f"{tmp}/{name}") as ws:
        fields = owner_fields() if owner else {}
        await send(ws, "session.create", mode=mode, modes=["dry-run", "background"], platform="windows", **fields)
        created = await until(ws, "session.created", brain="freefall/0.2")
        await until(ws, "computer.label.updated", label="Listening")
        await ws.send(frame())
        await send(ws, "media.frame.meta", seq=17, display=7)
        (s,) = set(hub.sessions) - before
        await s.ring.wait_first()
        await send(ws, "input.text.append", text=text)
        await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
        await until(ws, "task.updated", state="done", title=text)
        return created["provider"], s


def earlier(context):
    return context.split(HISTORY_START)[1].split(HISTORY_END)[0] if HISTORY_START in context else ""


def test_a_model_change_between_tasks_keeps_the_conversation(cfg, monkeypatch):
    """The Freefall window on Windows: a task, `model`, a follow-up. The new
    model plans the follow-up and is told what was asked and done before."""
    as_brain_host(monkeypatch, "windows")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    cfg.decider = cfg.stt = "fake"
    seen = []
    planners(monkeypatch, seen)
    first_spec = cfg.provider

    async def run():
        hub = Hub(cfg, owner_token=APP_OWNER_TOKEN, pick=model_pick.Watcher(cfg), keep_conversation=True)
        with socket_dir() as tmp:
            assert (await one_task(hub, tmp, "a", "tidy the report's first page"))[0] == first_spec
            # The user types `model` and picks the local one.
            model_pick.write(cfg, model_pick.check("ollama:gemma4:e4b", cfg))
            told, s = await one_task(hub, tmp, "b", "now make its title bigger")
            assert told == "ollama:gemma4:e4b", "session.created names the new model: the client's disclosure reads it"
            # Another mode has its own conversation, and the first one is still there after.
            await one_task(hub, tmp, "c", "what is on screen", mode="dry-run")
            await one_task(hub, tmp, "d", "and bigger again")
            # A program that did not start the brain is refused by it: it never reads the conversation.
            with pytest.raises(ConnectionClosed):
                await asyncio.wait_for(one_task(hub, tmp, "e", "what did the user ask before", owner=False), 5)
            # Half an hour later the earlier tasks are gone.
            hub.conversation.box[0] = [(t - HISTORY_TTL_S - 1, *rest) for t, *rest in hub.conversation.box[0]]
            await one_task(hub, tmp, "f", "a new start")

    asyncio.run(run())
    assert [spec for spec, _ in seen] == [first_spec] + ["ollama:gemma4:e4b"] * 4
    assert earlier(seen[0][1]) == ""
    follow_up = earlier(seen[1][1])
    assert f"""- User asked: "tidy the report's first page"; result: finished by {first_spec}""" in follow_up
    assert earlier(seen[2][1]) == "", "dry-run never sees what Background did"
    again = earlier(seen[3][1])
    assert (
        "tidy the report's first page" in again
        and "now make its title bigger" in again
        and "what is on screen" not in again
    )
    assert earlier(seen[4][1]) == ""


def test_without_the_flag_nothing_crosses_sessions(cfg, monkeypatch):
    as_brain_host(monkeypatch, "windows")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    cfg.decider = cfg.stt = "fake"
    seen = []
    planners(monkeypatch, seen)

    async def run():
        hub = Hub(cfg, owner_token=APP_OWNER_TOKEN)
        with socket_dir() as tmp:
            await one_task(hub, tmp, "a", "tidy the report's first page")
            _, s = await one_task(hub, tmp, "b", "now make its title bigger")
            assert s._history == [] and hub.conversation is None

    asyncio.run(run())
    assert all(HISTORY_START not in context for _, context in seen)


def test_serve_starts_on_the_pick_and_its_notes_are_about_that_model(cfg, monkeypatch, capsys):
    """A brain started after a pick (every `freefall-windows` run starts its
    own) plans with it, and does not ask for the key of a model it will not use."""
    model_pick.write(cfg, "ollama:gemma4:e4b")
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)
    served = []

    async def fake_serve(host, port, c):
        served.append(c)

    monkeypatch.setattr("freefall.server.serve", fake_serve)
    assert cli.main(["serve", "--port", "0", "--keep-conversation"]) in (0, None)
    out = capsys.readouterr().out
    assert "note: planner ollama:gemma4:e4b, picked with freefall model" in out
    assert "(provider=ollama:gemma4:e4b " in out
    assert "OPENROUTER_API_KEY" not in out, "no note about the key of the model that was replaced"
    (c,) = served
    assert c.keep_conversation is True and c.picked.current().provider == "ollama:gemma4:e4b"
    hub = Hub(c)
    assert hub.conversation is not None and hub.pick is c.picked
    # Named for this launch: the pick is left alone and not used.
    served.clear()
    assert cli.main(["serve", "--port", "0", "--provider", "fake:demo"]) in (0, None)
    # (The stand-in config ignores the flag: what counts is that the pick is not used.)
    assert f"(provider={cfg.provider} " in capsys.readouterr().out
    assert served[0].picked.current().provider == cfg.provider and Hub(served[0]).conversation is None
