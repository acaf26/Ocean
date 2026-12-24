"""The speech screen of the Windows launcher: list, download, and what it says
when the speech runtime cannot start."""

from freefall import speech_pick
from freefall.audio import local_speech


def screen(answers, installed=lambda spec: False, install=None, problem=lambda: None):
    said, got = [], []
    answers = iter(answers)

    def fetch(spec, progress):
        got.append(spec)
        for p in (0.1, 0.5, 1.0):
            progress(p)

    code = speech_pick.run(
        ask=lambda _: next(answers),
        say=said.append,
        install=install or fetch,
        installed=installed,
        problem=problem,
    )
    return code, said, got


def test_every_model_is_listed_with_its_size_and_a_note():
    listed = speech_pick.rows(lambda spec: spec == "whisper:small")
    assert [r.spec for r in listed] == list(local_speech.MODELS)
    assert all(r.note for r in listed), "a new model needs a line in NOTES"
    turbo = next(r for r in listed if r.spec == "whisper:turbo")
    assert 1000 < turbo.megabytes < 1200
    text = "\n".join(speech_pick.menu(listed))
    assert "whisper:small        downloaded" in text
    assert f"{turbo.megabytes} MB download" in text
    assert "not sent anywhere" in text and "For Hebrew, pick whisper:ivrit-turbo." in text
    assert local_speech.MODELS["whisper:ivrit-turbo"].languages == ("he",), "always told the language"


def test_a_number_downloads_that_model_and_shows_progress():
    number = list(local_speech.MODELS).index("whisper:turbo") + 1
    code, said, got = screen([str(number)])
    assert (code, got) == (0, ["whisper:turbo"])
    assert "  50%" in said and "  100%" in said
    assert said[-1] == "whisper:turbo is ready. Type talk to speak a request."


def test_enter_a_bad_number_and_a_downloaded_model_download_nothing():
    assert screen([""])[1:] != [] and screen([""])[2] == []
    code, said, got = screen(["99"])
    assert got == [] and said[-1].startswith("Type a number from 1 to")
    code, said, got = screen(["1"], installed=lambda spec: True)
    assert got == [] and said[-1].endswith("is already downloaded.")


def test_a_failed_download_says_why():
    def fail(spec, progress):
        raise local_speech.LocalSpeechError("Download failed (ConnectError). Check your connection and try again.")

    code, said, _ = screen(["1"], install=fail)
    assert code == 1 and said[-1].startswith("Not downloaded: Download failed")


def test_a_runtime_that_cannot_start_names_the_fix_and_lists_nothing(monkeypatch):
    code, said, got = screen(["1"], problem=lambda: "no runtime")
    assert (code, said, got) == (1, ["no runtime"], [])

    monkeypatch.setattr(local_speech, "python_supported", lambda: True)
    monkeypatch.setattr(local_speech, "runtime_available", lambda: True)

    def no_dll():
        raise ImportError("DLL load failed while importing onnxruntime_pybind11_state")

    why = speech_pick.runtime_problem(no_dll)
    assert "Visual C++ Redistributable" in why and "vc_redist.x64.exe" in why
    assert speech_pick.runtime_problem(lambda: None) is None
    monkeypatch.setattr(local_speech, "runtime_available", lambda: False)
    assert speech_pick.runtime_problem(lambda: None) == local_speech.NO_RUNTIME
