"""Drive: the client's own-terminal refusal is feedback, not the end of the task.

The Windows client refuses a Drive batch that would type into, click on or
scroll over Freefall's own terminal, before anything is sent
(`own_terminal: ...`, clients/windows/src/ownterm.rs). That one refusal is
safe to recover from, so the planner gets a hint and another turn
(MAX_RECOVERIES in a row at most). Every other Drive refusal still stops the
task: the real pointer and keyboard are in play.

No TCP, model or OS input: real WebSocket frames against a fake planner.
"""

import asyncio

from freefall.server.dispatch import DRIVE_RECOVERABLE, MAX_RECOVERIES, RECOVERY_HINTS, recoverable
from brain_host import as_brain_host
from test_background_recovery import planner, refuse
from test_server import ack, client, send, until

OWN = "own_terminal: Freefall's own terminal is in front or under the pointer; click the target app's window first"


def test_own_terminal_is_the_one_drive_refusal_with_a_hint():
    assert DRIVE_RECOVERABLE == {"own_terminal"}
    hint = recoverable(OWN, "drive")
    assert hint == RECOVERY_HINTS["own_terminal"]
    assert "own terminal" in hint and "do not type" in hint
    assert recoverable("own_terminal", "drive") == hint
    # Every other Drive refusal still stops the task, as before.
    for error in ("off_target_window", "off_target_window: the target app is not in front", "no_target_app"):
        assert recoverable(error, "drive") is None, error
    assert recoverable("background_focus: x", "drive") is None
    # Guide never acts; nothing there to recover.
    assert recoverable(OWN, "guide") is None
    # Background and dry-run keep their table.
    assert recoverable("no_target_app", "background") == RECOVERY_HINTS["no_target_app"]


def test_the_planner_gets_another_turn_after_an_own_terminal_refusal(monkeypatch):
    as_brain_host(monkeypatch, "windows")
    seen = []
    planner(monkeypatch, [["press ctrl+l"], ["click 10 10"], ['done "opened it"']], seen)

    async def run():
        async with client("drive", platform="windows", drive_consent=True) as (ws, s):
            s.cfg.provider = "openrouter:test/planner"
            await send(ws, "input.text.append", text="open gmail in chrome")
            first = (await until(ws, "computer.commands"))["cmds"][0]
            assert first["line"] == "press ctrl+l" and first["mode"] == "drive"
            await refuse(ws, first, OWN)
            second = (await until(ws, "computer.commands"))["cmds"][0]
            assert second["line"] == "click 10 10"
            await ack(ws, second)
            last = (await until(ws, "computer.commands"))["cmds"][0]
            assert last["line"] == 'done "opened it"'
            await ack(ws, last)
            await until(ws, "task.updated", state="done")
            assert not s.stopped

    asyncio.run(run())
    assert len(seen) == 3
    # The second turn was told why the first line did not run.
    assert "press ctrl+l did not run (own_terminal)" in seen[1][1]
    assert RECOVERY_HINTS["own_terminal"] in seen[1][1]


def test_own_terminal_refusals_in_a_row_are_capped(monkeypatch):
    as_brain_host(monkeypatch, "windows")
    seen = []
    planner(monkeypatch, [[f"press ctrl+{k}"] for k in "lkjhg"], seen)

    async def run():
        async with client("drive", platform="windows", drive_consent=True) as (ws, s):
            s.cfg.provider = "openrouter:test/planner"
            s.cfg.max_turns = 10
            await send(ws, "input.text.append", text="open gmail in chrome")
            for _ in range(MAX_RECOVERIES + 1):
                c = (await until(ws, "computer.commands"))["cmds"][0]
                await refuse(ws, c, OWN)
            await until(ws, "task.updated", state="stopped")

    asyncio.run(run())
    assert len(seen) == MAX_RECOVERIES + 1
