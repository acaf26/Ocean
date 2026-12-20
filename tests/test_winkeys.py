"""API keys saved with `freefall keys` (winkeys.py): the settings screen of
the Windows launcher. The store is Windows Credential Manager; these run it
against the in-memory store with the same interface."""

import argparse
import sys

import pytest

from freefall import cli, winkeys
from freefall.config import Config

KEY = "sk-or-v1-0123456789abcdef"


def keys(action=None, provider=None):
    return argparse.Namespace(action=action, provider=provider)


def answers(*lines):
    it = iter(lines)

    def ask(_prompt=""):
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None

    return ask


def test_a_pasted_key_is_saved_and_never_printed(capsys):
    store = winkeys.MemoryStore()
    code = cli.cmd_keys(keys(), ask=answers("1", ""), secret=lambda _p: f"  {KEY}\n", backend=store, environ={})
    out = capsys.readouterr()
    assert code == 0
    assert store.items == {"OPENROUTER_API_KEY": KEY}
    assert KEY not in out.out + out.err
    assert "OpenRouter key saved" in out.out
    # The screen is drawn again after the change and now says saved.
    assert out.out.count("  1  OpenRouter") == 2 and "  1  OpenRouter  saved" in out.out.replace("   ", " ")


def test_the_screen_lists_the_five_providers_and_where_each_key_comes_from(capsys):
    store = winkeys.MemoryStore({"ANTHROPIC_API_KEY": KEY})
    assert cli.cmd_keys(keys("list"), backend=store, environ={"OPENAI_API_KEY": "sk-env"}) == 0
    out = capsys.readouterr().out
    rows = [line.split() for line in out.splitlines() if line[:3].strip().isdigit()]
    assert [r[1] for r in rows] == ["OpenRouter", "OpenAI", "Anthropic", "Gemini", "DeepSeek"]
    assert "OPENAI_API_KEY from the environment is used" in out
    assert KEY not in out and "sk-env" not in out
    assert "Credential Manager" in out


def test_a_key_is_removed_with_d_and_its_number(capsys):
    store = winkeys.MemoryStore({"OPENAI_API_KEY": KEY})
    assert cli.cmd_keys(keys(), ask=answers("d2", "d 2", ""), backend=store, environ={}) == 0
    out = capsys.readouterr().out
    assert store.items == {}
    assert "OpenAI key removed." in out and "No OpenAI key was saved." in out


def test_enter_alone_cancels_a_paste_and_a_bad_paste_changes_nothing(capsys):
    store = winkeys.MemoryStore({"GEMINI_API_KEY": KEY})
    pastes = iter(["", "two words", "מפתח"])
    code = cli.cmd_keys(
        keys(), ask=answers("4", "4", "4", ""), secret=lambda _p: next(pastes), backend=store, environ={}
    )
    out = capsys.readouterr()
    assert code == 0 and store.items == {"GEMINI_API_KEY": KEY}
    assert "Nothing changed." in out.out
    assert out.err.count("Nothing changed.") == 2 and "two words" not in out.err


def test_set_and_delete_by_name_for_scripts(capsys, monkeypatch):
    import io

    store = winkeys.MemoryStore()
    monkeypatch.setattr(sys, "stdin", io.StringIO(KEY + "\n"))
    assert cli.cmd_keys(keys("set", "deepseek"), backend=store, environ={}) == 0
    assert store.items == {"DEEPSEEK_API_KEY": KEY}
    assert cli.cmd_keys(keys("delete", "DEEPSEEK_API_KEY"), backend=store, environ={}) == 0
    assert store.items == {}
    assert cli.cmd_keys(keys("set", "nobody"), backend=store, environ={}) == 2
    assert KEY not in "".join(capsys.readouterr())


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has the store")
def test_off_windows_it_says_to_use_the_environment(capsys):
    assert cli.cmd_keys(keys("list")) == 1
    assert "works on Windows only" in capsys.readouterr().err


def test_a_saved_key_wins_over_the_environment_and_the_environment_is_the_fallback():
    environ = {"OPENAI_API_KEY": "sk-env", "GEMINI_API_KEY": "g-env"}
    store = winkeys.MemoryStore({"OPENAI_API_KEY": "sk-saved", "OPENROUTER_API_KEY": KEY})
    saved = winkeys.Saved(["OPENAI_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY"], store, environ)
    assert saved.apply() == ["OPENAI_API_KEY", "OPENROUTER_API_KEY"]
    assert environ == {"OPENAI_API_KEY": "sk-saved", "OPENROUTER_API_KEY": KEY, "GEMINI_API_KEY": "g-env"}
    # Removed in the settings: the environment's own value is back, and a
    # variable that came only from the store is gone.
    store.items.clear()
    assert saved.apply() == []
    assert environ == {"OPENAI_API_KEY": "sk-env", "GEMINI_API_KEY": "g-env"}
    # Pasted while the brain runs: the next apply (a session start) has it.
    store.write("GEMINI_API_KEY", "g-saved")
    assert saved.apply() == ["GEMINI_API_KEY"] and environ["GEMINI_API_KEY"] == "g-saved"


def test_the_opt_out_and_a_store_that_fails_leave_the_environment_alone():
    class Broken(winkeys.MemoryStore):
        def read(self, name):
            raise winkeys.KeyStoreError("Windows Credential Manager could not read the saved key (error 5)")

    environ = {"OPENAI_API_KEY": "sk-env"}
    saved = winkeys.Saved(["OPENAI_API_KEY"], Broken(), environ)
    assert saved.apply() == [] and environ == {"OPENAI_API_KEY": "sk-env"} and "error 5" in saved.problem
    environ[winkeys.OPT_OUT_ENV] = "1"
    quiet = winkeys.Saved(["OPENAI_API_KEY"], winkeys.MemoryStore({"OPENAI_API_KEY": "x"}), environ)
    assert quiet.apply() == [] and environ["OPENAI_API_KEY"] == "sk-env"


def test_the_serve_note_says_a_key_comes_from_the_settings(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    cfg = Config(provider="openrouter:x/y", decider="local", stt="off")
    notes = cli.serve_notes(cfg, (), ["OPENROUTER_API_KEY"])
    assert notes[-1] == (
        "model openrouter:x/y uses OPENROUTER_API_KEY, saved with freefall keys (Windows Credential Manager)"
    )
    assert KEY not in " ".join(notes)


def test_the_brain_reads_saved_keys_again_when_a_session_starts(monkeypatch):
    """A key pasted while the brain runs reaches the next task."""
    import asyncio

    from freefall.server import Hub

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    store = winkeys.MemoryStore()
    cfg = Config(provider="openrouter:x/y", decider="local", stt="off")
    cfg.saved_keys = cli._saved_keys(cfg, store)
    assert cfg.saved_keys.apply() == [] and cfg.api_key("openrouter") is None
    store.write("OPENROUTER_API_KEY", KEY)

    class Ws:
        class request:
            path = "/elsewhere"

        async def close(self, *a):
            pass

        async def recv(self):
            raise AssertionError

    hub = Hub(cfg)

    class Stop(Exception):
        pass

    def session(*a, **k):
        raise Stop

    monkeypatch.setattr("freefall.server.Session", session)
    ws = Ws()
    ws.request.path = "/v1/session"
    with pytest.raises(Stop):
        asyncio.run(hub.websocket(ws))
    assert cfg.api_key("openrouter") == KEY
    cfg.saved_keys.backend.delete("OPENROUTER_API_KEY")
    cfg.saved_keys.apply()  # restores the environment for the tests after this


def test_the_credential_blob_fits_and_the_target_names_the_app():
    assert winkeys.TARGET_PREFIX.endswith(":") and len((winkeys.MAX_KEY_CHARS * "x").encode("utf-16-le")) <= 2560
    assert winkeys.clean(f' "{KEY}" ') == KEY
    for bad in ("", "   ", "a b", "a\nb", "x" * 1001):
        with pytest.raises(winkeys.KeyStoreError):
            winkeys.clean(bad)
