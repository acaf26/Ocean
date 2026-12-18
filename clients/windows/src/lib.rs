//! Freefall client for Windows.
//!
//! The session, protocol, safety and privacy rules come from
//! `freefall-client-core`. This crate adds the Windows backends:
//!
//! - capture: Windows.Graphics.Capture. Full screen (the default): one
//!   monitor item. Private mode (opt-in): one item per top-level window of
//!   the bound process (pid plus creation time), composited on black; no
//!   window, no frame ([`frame`], [`winlist`], `win::capture`).
//! - accessibility: UI Automation, one cache request on the target's own
//!   windows; password fields are never read ([`uia`], `win::ax`).
//! - input: UIA patterns (Invoke, Toggle, Select, Value, SetFocus) for
//!   element lines and posted window messages for raw lines in background
//!   mode, never moving the pointer ([`background`]); SendInput tagged with
//!   EVENT_TAG only in drive mode, refused while a modifier is held ([`keys`]).
//!   Drive runs only after this run's consent ([`drive_notice`], asked on
//!   every run, never saved), with the brain this launch started.
//! - user monitor: low-level keyboard and mouse hooks; Esc twice stops
//!   everything, user input takes over ([`hooks`], `win::monitor`).
//!
//! Everything that decides something is OS-neutral and tested on any OS.
//! The `win` module only calls the Windows APIs and is compiled on Windows
//! (checked from a Mac with `make check-windows`).

pub mod background;
pub mod brain;
pub mod frame;
pub mod hooks;
pub mod keys;
pub mod uia;
pub mod winlist;

#[cfg(windows)]
pub mod win;

use freefall_client_core::consent::{self, Gate};
use freefall_client_core::fakes;
use freefall_client_core::protocol::Mode;
use freefall_client_core::runner::{self, Args, Caps, FAKE_TARGET, RunHooks};

pub const CLIENT_NAME: &str = concat!(
    "freefall-windows/",
    env!("CARGO_PKG_VERSION_MAJOR"),
    ".",
    env!("CARGO_PKG_VERSION_MINOR")
);

/// Shown before the first frame: what is shared, with whom, and how to stop.
pub fn disclosure(a: &Args) -> String {
    let what = match &a.private {
        Some(name) => format!("only the windows of {name} (Private mode)"),
        None => format!("your full screen (display {})", a.display.unwrap_or(1)),
    };
    format!(
        "Freefall is sharing {what} with the brain at {} until this run ends. \
         Windows draws a yellow border around what is shared. Press Esc twice to stop everything. \
         Esc twice may not reach Freefall while a window running as administrator has focus; \
         click another window first, or close this terminal to stop.",
        a.brain
    )
}

/// Shown before a Drive run, on every run: what Drive does, how to stop it,
/// and what is not yet known. With `--drive-consent` it is still shown; the
/// typed question ([`consent::DRIVE_PROMPT`]) follows it otherwise.
pub fn drive_notice(a: &Args) -> String {
    let place = match &a.private {
        Some(name) => format!("only on {name}'s windows"),
        None => format!("on display {}", a.display.unwrap_or(1)),
    };
    format!(
        "Drive mode is experimental on Windows: tested with fakes and on a CI desktop, not yet on a physical PC.\n\
         Freefall will move your real mouse and type with your real keyboard {place}.\n\
         Esc twice stops everything. Moving the mouse or pressing a key interrupts the current step.\n\
         Esc twice may not reach Freefall while a window running as administrator has focus (Freefall cannot\n\
         act in such a window either): click a normal window first, or close this terminal.\n\
         Do not hold Shift, Ctrl, Alt or Win while it works. Steps that need a confirmation are denied.\n\
         This is asked on every run and not remembered."
    )
}

/// A Drive run whose brain this launch did not start (it holds no token we
/// gave it): refused before connecting.
pub const DRIVE_NEEDS_OWN_BRAIN: &str = "nothing done: Drive needs the brain Freefall starts itself, and the brain \
     at this address was started some other way. Close that brain (the \"Freefall brain\" window or \
     freefall-brain.cmd) and run again, or start Freefall from the Start menu";

/// The binary: `--fake` runs the fake backends on any OS; otherwise the real
/// Windows backends (Windows only).
pub fn main() -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let a = match runner::parse_args_for(&args, Caps { drive: true }) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return 2;
        }
    };
    // Drive: the user's yes for this run, first: before a brain starts,
    // before any backend or hook. Asked every run, never saved; --yes and
    // the brain have no part in it.
    let drive_consent = a.mode == Mode::Drive;
    if drive_consent && let Err(e) = consent::drive_terminal(a.drive_consent, &drive_notice(&a)) {
        return runner::exit_code(Err(e));
    }
    let print = |line: String| println!("{line}");
    let result = if a.fake {
        // --fake never starts a brain: it is the Start menu entry's check
        // for one that already answers. A fake Drive run is gated the same
        // way; it touches nothing.
        let backends = fakes::backends(a.private.as_ref().map(|_| FAKE_TARGET)).0;
        let hooks = RunHooks {
            drive_consent,
            ..RunHooks::fake()
        };
        runner::run_with_output(CLIENT_NAME, &a, backends, hooks, print).map_err(explain)
    } else {
        run_real(&a, drive_consent, print)
    };
    runner::exit_code(result)
}

/// A real run, with the bundled brain started first when none listens
/// (public #1213), before anything is shared. `drive_consent`: this run's
/// drive gate said yes.
fn run_real(a: &Args, drive_consent: bool, print: impl FnMut(String)) -> Result<(), String> {
    let exe = std::env::current_exe().unwrap_or_default();
    let ensured = brain::ensure(&a.brain, &exe, brain::START_WAIT)?;
    let mut started = ensured.started;
    if let Some(b) = &started {
        for note in b.notes() {
            eprintln!("brain: {note}");
        }
    }
    // The brain may listen on the next free port (another program held the asked one).
    let a = &Args {
        brain: ensured.url,
        ..a.clone()
    };
    let owner_token = ensured.owner_token;
    // Drive acts only for the brain this launch started (or the Start menu
    // launcher's): its token proves it. A brain started some other way could
    // be any program on the port; nothing connects.
    if a.mode == Mode::Drive && owner_token.is_none() {
        return Err(DRIVE_NEEDS_OWN_BRAIN.into());
    }
    // A run without --text only checks the connection: no capture backend,
    // no input hooks; the fake ones stand in and no frame is sent. It still
    // proves the token of the brain this run started.
    let result = if a.text.is_none() {
        let backends = fakes::backends(None).0;
        let hooks = RunHooks {
            owner_token,
            drive_consent,
            ..RunHooks::fake()
        };
        runner::run_with_output(CLIENT_NAME, a, backends, hooks, print)
    } else {
        real(a, owner_token, drive_consent, print)
    };
    match &mut started {
        // The brain this run started: if it died, its own output says why.
        Some(b) => result.map_err(|e| match b.exited() {
            Some(why) => format!("{e}\n{why}"),
            None => e,
        }),
        None => result.map_err(explain),
    }
}

/// "cannot reach the brain" alone does not say what to do: add how to start
/// one. Only for a brain this run did not start.
pub fn explain(error: String) -> String {
    if error.starts_with("cannot reach the brain:") {
        format!("{error}\n{}", brain::START_HINT)
    } else {
        error
    }
}

#[cfg(windows)]
fn real(a: &Args, owner_token: Option<String>, drive_consent: bool, output: impl FnMut(String)) -> Result<(), String> {
    // Acting modes need true per-monitor DPI awareness (physical pixels).
    win::init(matches!(a.mode, Mode::Drive | Mode::Background))?;
    let target = a.private.as_deref().map(win::find_target).transpose()?;
    let backends = win::backends(target, a.mode == Mode::Background)?;
    let monitor = win::monitor::Monitor::start()?;
    let hooks = RunHooks {
        // Unused without --private (full screen binds nothing).
        target: target.unwrap_or(FAKE_TARGET),
        // The session owns the monitor; the hooks come off when it ends.
        user_events: Box::new(move || monitor.drain()),
        // What is shared, printed once the user said yes.
        consent: Some(Gate::terminal(a.yes).sharing(disclosure(a))),
        owner_token,
        drive_consent,
    };
    runner::run_with_output(CLIENT_NAME, a, backends, hooks, output)
}

#[cfg(not(windows))]
fn real(a: &Args, owner_token: Option<String>, drive_consent: bool, _: impl FnMut(String)) -> Result<(), String> {
    let _ = RunHooks {
        target: FAKE_TARGET,
        user_events: Box::new(Vec::new),
        consent: Some(Gate::terminal(a.yes)),
        owner_token,
        drive_consent,
    };
    Err("the real Windows backends run on Windows only; use --fake here".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn client_name_reports_the_package_release() {
        let release = CLIENT_NAME.strip_prefix("freefall-windows/").unwrap();
        assert!(release.split('.').eq(env!("CARGO_PKG_VERSION").split('.').take(2)));
    }

    #[test]
    fn the_disclosure_names_what_is_shared() {
        let full = runner::parse_args(&["--fake".to_string()]).unwrap();
        assert!(disclosure(&full).contains("full screen"));
        assert!(disclosure(&full).contains("Esc twice"));
        assert!(
            disclosure(&full).contains("running as administrator has focus"),
            "the hooks' known gap is said"
        );
        let private = runner::parse_args(&["--private".to_string(), "notepad".to_string()]).unwrap();
        assert!(disclosure(&private).contains("only the windows of notepad"));
        assert!(disclosure(&full).contains("(display 1)"));
        let second = runner::parse_args(&["--display".to_string(), "2".to_string()]).unwrap();
        assert!(
            disclosure(&second).contains("your full screen (display 2)"),
            "{}",
            disclosure(&second)
        );
    }

    fn drive_args(rest: &[&str]) -> Args {
        let mut args = vec!["--mode".to_string(), "drive".to_string()];
        args.extend(rest.iter().map(|s| s.to_string()));
        runner::parse_args_for(&args, Caps { drive: true }).unwrap()
    }

    #[test]
    fn the_drive_notice_says_where_it_acts_how_to_stop_and_what_is_untested() {
        let full = drive_notice(&drive_args(&[]));
        assert!(full.contains("real keyboard on display 1."), "{full}");
        assert!(full.starts_with("Drive mode is experimental on Windows"), "{full}");
        assert!(full.contains("not yet on a physical PC"), "{full}");
        assert!(full.contains("Esc twice stops everything"), "{full}");
        assert!(full.contains("running as administrator"), "{full}");
        assert!(full.contains("confirmation are denied"), "{full}");
        assert!(full.contains("asked on every run and not remembered"), "{full}");
        assert!(full.is_ascii());
        let second = drive_notice(&drive_args(&["--display", "2"]));
        assert!(second.contains("real keyboard on display 2."), "{second}");
        let private = drive_notice(&drive_args(&["--private", "notepad"]));
        assert!(private.contains("only on notepad's windows."), "{private}");
        // The notice is not the question: the prompt is added only when asked.
        assert!(!full.contains(consent::DRIVE_PROMPT.trim()));
    }

    #[test]
    fn the_windows_binary_parses_drive_and_linux_style_parsing_does_not() {
        assert_eq!(drive_args(&[]).mode, Mode::Drive);
        assert!(runner::parse_args(&["--mode".to_string(), "drive".to_string()]).is_err());
    }

    #[test]
    fn a_refused_brain_says_how_to_start_one() {
        let refused = "cannot reach the brain: connection refused (os error 10061)".to_string();
        let explained = explain(refused.clone());
        assert!(explained.starts_with(&refused));
        assert!(explained.contains("freefall-brain.cmd"), "{explained}");
        assert!(explained.contains("--port"), "{explained}");
        let other = "handshake failed: bad response".to_string();
        assert_eq!(explain(other.clone()), other);
    }

    #[test]
    fn real_backends_say_where_they_run() {
        #[cfg(not(windows))]
        assert!(
            real(&runner::parse_args(&[]).unwrap(), None, false, |_| {})
                .unwrap_err()
                .contains("Windows only")
        );
    }
}
