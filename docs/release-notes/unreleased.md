# Unreleased

Notes for the next release file in this folder (`<tag>.md`). Not released yet.

## Windows

- **Drive mode (experimental).** `freefall-windows --mode drive` moves the real mouse and types with the real keyboard, after consent for that one run: type `drive` at the notice, or pass `--drive-consent`. It is never saved; `--yes` never grants it. It needs the brain that launch started. Tested with fakes and on the CI runner's desktop, not yet on a physical PC, a scaled display or a second monitor.
- **Start menu entry lets you pick the mode.** Type `mode` at the task prompt: dry-run (the default), background (one app, pointer untouched) or drive (after typing `drive` in that window).
- **`--display N`** shares display N instead of the primary one in a full-screen run.
- **Drive and Background check DPI awareness** and stop with what to change when Windows forces another mode, instead of clicking in the wrong place.
- **The launcher no longer needs System32 on PATH** (`timeout` and `ping` by full path).

- **Steps that need a confirmation ask in a Yes/No box** (Drive and Background, with a terminal on stdin, without `--yes`) instead of being denied. No is the default button; no answer in 55 seconds, Esc twice, or a window that cannot come back to the front after Yes all mean No. Piped stdin, `--yes` and `--fake` still deny them.
- **Drive never types into or clicks on Ocean's own terminal.** The terminal is minimized while Drive works and restored at the end; a step that would reach it is refused before anything is sent (`own_terminal`) and the brain plans another; the console's pending input is dropped when the run ends. Ocean cannot drive the terminal app that hosts it.
- **Keys set after login work from the Start menu.** `freefall serve` on Windows reads a missing key variable (for example `OPENROUTER_API_KEY`) from your user environment variables. The value is never printed; `FREEFALL_NO_USER_ENV_KEYS=1` turns it off.
- **Local models to download: type `download` in the Ocean window.** The newest model of each family in Ollama's library that takes images, with download size, rough memory need and whether it fits this computer; a number downloads it through Ollama with progress and offers to use it (`freefall model get`). Sizes are checked with Ollama's registry when it answers.
- **API key settings: type `keys` in the Ocean window.** Paste the key of OpenRouter, OpenAI, Anthropic, Gemini or DeepSeek; it is kept in Windows Credential Manager for your Windows account (never a file, never printed) and the next task uses it, with nothing to restart. A saved key wins over the same environment variable, which stays the fallback (`freefall keys`; `FREEFALL_NO_SAVED_KEYS=1` turns it off).
- **Windows: speak a request with `talk`.** The Windows client records the default microphone until Enter (`freefall-windows --talk`) and the brain transcribes it on this computer; the installer now carries the on-device speech runtime, and `speech` in the Ocean window lists the speech models with their download size and downloads one (`freefall speech`). New speech model `whisper:ivrit-turbo`: ivrit.ai's Whisper large-v3-turbo trained for Hebrew, from ivrit.ai's own ONNX build, pinned by revision and file hashes. Not yet run on a physical PC.
- **A model picker: type `model` in the Ocean window.** It lists the hosted models whose key is set and the models pulled in Ollama on this computer (for example `gemma4:e4b`), says who gets the screen for each, and saves the choice (`freefall model`, `model-pick.json` in the data folder). The running brain uses it from the next task on; the client names the new recipients before the first frame. A planner named for the launch (`--provider`, `FREEFALL_PROVIDER`) wins over the pick.
- **The conversation follows the model.** The Start menu's brain runs with `serve --keep-conversation`: the last tasks of the window (request and result; in memory, six tasks, 30 minutes, per mode) are context for the next task, whichever model plans it. Each task is still a session of its own.
- **Every mode gets five minutes per task from the Start menu** (`--seconds 300`): a model on this computer can take minutes for one step.
- **`Ocean-<version>-x64-setup.exe`.** A setup around the MSI (`FreefallSetup.wxs`), built and install-checked with it (`check-setup.ps1`). The "Windows installer" workflow builds both by hand, and publishes them as a pre-release on a `windows-v<version>` tag.
- **Gemma 4 counts as a model that sees the screen** (`VISION_HINTS`). The picker asks Ollama what each model takes and uses the name only for an older Ollama.

Linux keeps refusing Drive.
