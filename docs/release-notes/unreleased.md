# Unreleased

Notes for the next release file in this folder (`<tag>.md`). Not released yet.

## Windows

- **Drive mode (experimental).** `freefall-windows --mode drive` moves the real mouse and types with the real keyboard, after consent for that one run: type `drive` at the notice, or pass `--drive-consent`. It is never saved; `--yes` never grants it. It needs the brain that launch started. Tested with fakes and on the CI runner's desktop, not yet on a physical PC, a scaled display or a second monitor. Steps that need a confirmation are denied.
- **Start menu entry lets you pick the mode.** Type `mode` at the task prompt: dry-run (the default), background (one app, pointer untouched) or drive (after typing `drive` in that window).
- **`--display N`** shares display N instead of the primary one in a full-screen run.
- **Drive and Background check DPI awareness** and stop with what to change when Windows forces another mode, instead of clicking in the wrong place.
- **The launcher no longer needs System32 on PATH** (`timeout` and `ping` by full path).

Linux keeps refusing Drive.
