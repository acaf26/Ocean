"""The speech screen of the Windows launcher (`freefall speech`): the speech
models that run on this computer, with the download size of each, and a
download without a terminal command.

A spoken request (`talk` in the launcher) is transcribed by one of these on
this computer; the recording is never sent to a hosted service unless the
launch names one (`--stt`). The models and their pinned files are
audio/local_speech.MODELS; this module only lists them and asks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .audio import local_speech

# What each model is for, in the launcher's words. Parakeet and Canary know
# European languages only; Whisper detects the language, Hebrew included;
# ivrit.ai's Whisper is trained for Hebrew and always transcribes as Hebrew.
NOTES = {
    "parakeet:v3": "25 European languages, no Hebrew; fast",
    "canary:180m-flash": "English, German, French, Spanish; smallest",
    "whisper:small": "many languages, Hebrew included; lighter and less exact",
    "whisper:turbo": "many languages, Hebrew included; detects the language",
    "whisper:ivrit-turbo": "Hebrew only, trained for Hebrew by ivrit.ai; the best for Hebrew",
}

# Importing the speech runtime fails on a Windows without Microsoft's C++
# runtime (onnxruntime's wheel does not carry msvcp140.dll).
NEEDS_VC_RUNTIME = (
    "The speech runtime could not start on this Windows ({why}). It needs the Microsoft Visual C++ "
    "Redistributable (x64): install it from https://aka.ms/vs/17/release/vc_redist.x64.exe, then type speech again."
)


@dataclass(frozen=True)
class Row:
    spec: str
    megabytes: int
    ready: bool
    note: str


def rows(installed: Callable[[str], bool] = local_speech.installed) -> list[Row]:
    out = []
    for spec, model in local_speech.MODELS.items():
        size = sum(size for _, size, _ in model.files.values())
        out.append(Row(spec, round(size / 1_000_000), installed(spec), NOTES.get(spec, "")))
    return out


def menu(listed: list[Row]) -> list[str]:
    lines = [
        "Speech models that run on this computer. A spoken request (type talk) is transcribed here;",
        "the recording is not sent anywhere.",
        "",
    ]
    for n, row in enumerate(listed, 1):
        state = "downloaded" if row.ready else f"{row.megabytes} MB download"
        lines.append(f"  {n}. {row.spec:<20} {state:<17} {row.note}")
    lines += ["", "For Hebrew, pick whisper:ivrit-turbo."]
    return lines


def runtime_problem(load: Callable[[], object] | None = None) -> str | None:
    """Why the speech runtime cannot be used here, or None."""
    if not local_speech.python_supported():
        return local_speech.UNSUPPORTED
    if not local_speech.runtime_available():
        return local_speech.NO_RUNTIME
    try:
        if load is None:
            import onnxruntime  # noqa: F401
        else:
            load()
    except (ImportError, OSError) as exc:
        return NEEDS_VC_RUNTIME.format(why=type(exc).__name__)
    return None


def run(
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    install: Callable[..., object] = local_speech.install,
    installed: Callable[[str], bool] = local_speech.installed,
    problem: Callable[[], str | None] = runtime_problem,
) -> int:
    """The screen: list, ask for a number, download. 0 unless a download failed."""
    why = problem()
    if why:
        say(why)
        return 1
    listed = rows(installed)
    for line in menu(listed):
        say(line)
    try:
        answer = ask("Number to download (Enter to go back): ").strip()
    except EOFError:
        return 0
    if not answer:
        return 0
    if not answer.isdigit() or not 1 <= int(answer) <= len(listed):
        say(f"Type a number from 1 to {len(listed)}.")
        return 0
    row = listed[int(answer) - 1]
    if row.ready:
        say(f"{row.spec} is already downloaded.")
        return 0
    say(f"Downloading {row.spec} ({row.megabytes} MB). Ctrl+C stops it.")
    shown = -1

    def progress(p: float) -> None:
        nonlocal shown
        step = int(p * 20)
        if step > shown:
            shown = step
            say(f"  {step * 5}%")

    try:
        install(row.spec, progress)
    except local_speech.LocalSpeechError as exc:
        say(f"Not downloaded: {exc}")
        return 1
    except KeyboardInterrupt:
        say("Stopped. Nothing partial is kept.")
        return 1
    say(f"{row.spec} is ready. Type talk to speak a request.")
    return 0
