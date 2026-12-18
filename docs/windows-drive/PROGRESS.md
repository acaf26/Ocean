# Progress

Done: steps 1-9; PR #4 merged (cea386c); PR #5 merged (015605e): CI keeps the tested MSI as a download.
Round 2 (DESIGN-2.md, PLAN.md R1-R9) on branch windows-drive-round2: confirm box, own-terminal guard, keys from user env.
- R1 done: core ask seam (`Confirmer`, `confirm_timeout`, session asks without blocking; no confirmer set yet, behaviour unchanged).
- R2 done: `RunHooks.confirmer` (to the session) and `RunHooks.before_capture` (after consent, before the first frame); Linux and tests pass None and a no-op.
- R3 done: pure `confirm.rs` (box title and text) and `ownterm.rs` (`Own`, `ancestors`, `launch_window`, `require_not_own`); not called yet.
- R4 done: own-terminal guard in Drive (detect once at launch, minimize while working, refuse batches that reach it, flush console input at the end). Compiles for Windows; Win32 parts not run here.
- R5 done: the brain recovers from `own_terminal` in Drive (hint, at most MAX_RECOVERIES in a row); every other Drive refusal still stops.
- R6 done: Windows Yes/No box for steps that need a confirmation (Drive and Background, terminal on stdin, no `--yes`); notice updated. Compiles for Windows; the box itself not run here.
- R7 done: `freefall serve` on Windows fills missing key variables from HKCU\Environment (opt out `FREEFALL_NO_USER_ENV_KEYS=1`); the note names the variable only.
- R8 done: launcher drive notice (Yes/No box, window minimized), its pytest, clients/windows/README.md (confirmation box, own-terminal rule and limit, keys from the user environment), docs/release-notes/unreleased.md. Full check set green.
Next: R9, the PR into main of partham20/freefall (left to the session that asked for this work; not opened here). Then the real-PC retest in PLAN.md "Retest on the real PC".
