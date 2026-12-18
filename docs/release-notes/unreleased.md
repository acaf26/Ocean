# Unreleased

Notes for the next release file in this folder (`<tag>.md`). Not released yet.

## Windows

- **Drive mode (experimental).** `freefall-windows --mode drive` moves the real mouse and types with the real keyboard, after consent for that one run: type `drive` at the notice, or pass `--drive-consent`. It is never saved; `--yes` never grants it. It needs the brain that launch started. Tested with fakes and on the CI runner's desktop, not yet on a physical PC, a scaled display or a second monitor.
- **Start menu entry lets you pick the mode.** Type `mode` at the task prompt: dry-run (the default), background (one app, pointer untouched) or drive (after typing `drive` in that window).
- **`--display N`** shares display N instead of the primary one in a full-screen run.
- **Drive and Background check DPI awareness** and stop with what to change when Windows forces another mode, instead of clicking in the wrong place.
- **The launcher no longer needs System32 on PATH** (`timeout` and `ping` by full path).

- **Steps that need a confirmation ask in a Yes/No box** (Drive and Background, with a terminal on stdin, without `--yes`) instead of being denied. No is the default button; no answer in 55 seconds, Esc twice, or a window that cannot come back to the front after Yes all mean No. Piped stdin, `--yes` and `--fake` still deny them.
- **Drive never types into or clicks on Freefall's own terminal.** The terminal is minimized while Drive works and restored at the end; a step that would reach it is refused before anything is sent (`own_terminal`) and the brain plans another; the console's pending input is dropped when the run ends. Freefall cannot drive the terminal app that hosts it.
- **Keys set after login work from the Start menu.** `freefall serve` on Windows reads a missing key variable (for example `OPENROUTER_API_KEY`) from your user environment variables. The value is never printed; `FREEFALL_NO_USER_ENV_KEYS=1` turns it off.

Linux keeps refusing Drive.
