//! Ocean client for Windows.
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
pub mod confirm;
pub mod frame;
pub mod hooks;
pub mod keys;
pub mod ownterm;
pub mod talk;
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
        "Ocean is sharing {what} with the brain at {} until this run ends. \
         Windows draws a yellow border around what is shared. Press Esc twice to stop everything. \
         Esc twice may not reach Ocean while a window running as administrator has focus; \
         click another window first, or close this terminal to stop.",
        a.brain
    )
}

/// Does this run ask the user about steps that need a confirmation (a
/// Yes/No box)? Only a real run in Drive or Background, with a terminal on
/// stdin and without `--yes`; every other run denies them, as before.
pub fn asks(a: &Args, stdin_is_terminal: bool) -> bool {
    !a.fake && !a.yes && stdin_is_terminal && matches!(a.mode, Mode::Drive | Mode::Background)
}

/// Shown before a Drive run, on every run: what Drive does, how to stop it,
/// and what is not yet known. With `--drive-consent` it is still shown; the
/// typed question ([`consent::DRIVE_PROMPT`]) follows it otherwise. `asks`:
/// steps that need a confirmation are asked in a box ([`asks`]), else denied.
pub fn drive_notice(a: &Args, asks: bool) -> String {
    let place = match &a.private {
        Some(name) => format!("only on {name}'s windows"),
        None => format!("on display {}", a.display.unwrap_or(1)),
    };
    let confirmations = if asks {
        "Steps that need a confirmation ask you in a Yes/No box; no answer in 55 seconds means No."
    } else {
        "Steps that need a confirmation are denied."
    };
    format!(
        "Drive mode is experimental on Windows: tested with fakes and on a CI desktop, not yet on a physical PC.\n\
         Ocean will move your real mouse and type with your real keyboard {place}.\n\
         Esc twice stops everything. Moving the mouse or pressing a key interrupts the current step.\n\
         Esc twice may not reach Ocean while a window running as administrator has focus (Ocean cannot\n\
         act in such a window either): click a normal window first, or close this terminal.\n\
         Do not hold Shift, Ctrl, Alt or Win while it works. {confirmations}\n\
         This terminal is minimized while Ocean works and comes back when it ends; Ocean never types into it.\n\
         This is asked on every run and not remembered."
    )
}

/// A Drive run whose brain this launch did not start (it holds no token we
/// gave it): refused before connecting.
pub const DRIVE_NEEDS_OWN_BRAIN: &str = "nothing done: Drive needs the brain Ocean starts itself, and the brain \
     at this address was started some other way. Close that brain (the \"Ocean brain\" window or \
     freefall-brain.cmd) and run again, or start Ocean from the Start menu";

/// The binary: `--fake` runs the fake backends on any OS; otherwise the real
/// Windows backends (Windows only).
pub fn main() -> i32 {
    // The window in front right now, before any question or brain start:
    // a terminal there is ours (rule C in `ownterm`), so Drive never types
    // into it.
    #[cfg(windows)]
    let launch_front = win::ownterm::front();
    #[cfg(not(windows))]
    let launch_front = 0;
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
    let notice = || drive_notice(&a, asks(&a, std::io::IsTerminal::is_terminal(&std::io::stdin())));
    if drive_consent && let Err(e) = consent::drive_terminal(a.drive_consent, &notice()) {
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
        run_real(&a, drive_consent, launch_front, print)
    };
    runner::exit_code(result)
}

/// A real run, with the bundled brain started first when none listens
/// (public #1213), before anything is shared. `drive_consent`: this run's
/// drive gate said yes. `launch_front`: the window in front when `main` began.
fn run_real(a: &Args, drive_consent: bool, launch_front: isize, print: impl FnMut(String)) -> Result<(), String> {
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
    let result = if a.text.is_none() && !a.talk {
        let backends = fakes::backends(None).0;
        let hooks = RunHooks {
            owner_token,
            drive_consent,
            ..RunHooks::fake()
        };
        runner::run_with_output(CLIENT_NAME, a, backends, hooks, print)
    } else {
        real(a, owner_token, drive_consent, launch_front, print)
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
fn real(
    a: &Args,
    owner_token: Option<String>,
    drive_consent: bool,
    launch_front: isize,
    output: impl FnMut(String),
) -> Result<(), String> {
    use std::cell::RefCell;
    use std::rc::Rc;

    // Acting modes need true per-monitor DPI awareness (physical pixels).
    win::init(matches!(a.mode, Mode::Drive | Mode::Background))?;
    let target = a.private.as_deref().map(win::find_target).transpose()?;
    // Drive never reaches Ocean's own terminal (decided once, here).
    let own = if a.mode == Mode::Drive {
        win::ownterm::detect(launch_front)
    } else {
        ownterm::Own::none()
    };
    let backends = win::backends(target, a.mode == Mode::Background, own.clone())?;
    let monitor = win::monitor::Monitor::start()?;
    // Steps that need a confirmation: a Yes/No box when someone is there to
    // answer it (a terminal on stdin, no --yes), else denied as before.
    let confirmer: Option<Box<dyn freefall_client_core::safety::Confirmer>> =
        if asks(a, std::io::IsTerminal::is_terminal(&std::io::stdin())) {
            Some(Box::new(win::confirm::WinConfirmer::new()))
        } else {
            None
        };
    // Drive: after the last terminal question and before the first frame,
    // the terminal gets out of the way; it comes back when this returns.
    let minimized: Rc<RefCell<Option<win::ownterm::Minimized>>> = Rc::default();
    let before_capture: Box<dyn FnMut()> = if a.mode == Mode::Drive {
        let cell = minimized.clone();
        Box::new(move || *cell.borrow_mut() = Some(win::ownterm::minimize_if_front(&own)))
    } else {
        Box::new(|| {})
    };
    let hooks = RunHooks {
        // Unused without --private (full screen binds nothing).
        target: target.unwrap_or(FAKE_TARGET),
        // The session owns the monitor; the hooks come off when it ends.
        user_events: Box::new(move || monitor.drain()),
        // What is shared, printed once the user said yes.
        consent: Some(Gate::terminal(a.yes).sharing(disclosure(a))),
        owner_token,
        drive_consent,
        confirmer,
        before_capture,
        // --talk: the default microphone, until Enter.
        recorder: a.talk.then(win::mic::recorder),
    };
    let result = runner::run_with_output(CLIENT_NAME, a, backends, hooks, output);
    // The session is gone (nothing held): restore the terminal, drop its input.
    drop(minimized.borrow_mut().take());
    result
}

#[cfg(not(windows))]
fn real(
    a: &Args,
    owner_token: Option<String>,
    drive_consent: bool,
    _launch_front: isize,
    _: impl FnMut(String),
) -> Result<(), String> {
    let _ = RunHooks {
        target: FAKE_TARGET,
        user_events: Box::new(Vec::new),
        consent: Some(Gate::terminal(a.yes)),
        owner_token,
        drive_consent,
        confirmer: None,
        before_capture: Box::new(|| {}),
        recorder: None,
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
        let full = drive_notice(&drive_args(&[]), false);
        assert!(full.contains("real keyboard on display 1."), "{full}");
        assert!(full.starts_with("Drive mode is experimental on Windows"), "{full}");
        assert!(full.contains("not yet on a physical PC"), "{full}");
        assert!(full.contains("Esc twice stops everything"), "{full}");
        assert!(full.contains("running as administrator"), "{full}");
        assert!(full.contains("confirmation are denied"), "{full}");
        assert!(full.contains("asked on every run and not remembered"), "{full}");
        assert!(full.contains("This terminal is minimized while Ocean works"), "{full}");
        assert!(full.contains("Ocean never types into it"), "{full}");
        assert!(full.is_ascii());
        // Someone at the terminal: steps are asked in a box, never denied silently.
        let asked = drive_notice(&drive_args(&[]), true);
        assert!(asked.contains("ask you in a Yes/No box"), "{asked}");
        assert!(asked.contains("no answer in 55 seconds means No"), "{asked}");
        assert!(!asked.contains("are denied"), "{asked}");
        assert!(asked.is_ascii());
        let second = drive_notice(&drive_args(&["--display", "2"]), false);
        assert!(second.contains("real keyboard on display 2."), "{second}");
        let private = drive_notice(&drive_args(&["--private", "notepad"]), false);
        assert!(private.contains("only on notepad's windows."), "{private}");
        // The notice is not the question: the prompt is added only when asked.
        assert!(!full.contains(consent::DRIVE_PROMPT.trim()));
    }

    #[test]
    fn only_a_real_acting_run_with_someone_at_the_terminal_asks() {
        let drive = drive_args(&[]);
        assert!(asks(&drive, true));
        assert!(!asks(&drive, false), "stdin from a file or a pipe: denied");
        assert!(
            !asks(&drive_args(&["--yes"]), true),
            "--yes answers recipients only, never a step"
        );
        assert!(!asks(&drive_args(&["--fake"]), true), "a fake run never asks");
        let background =
            runner::parse_args(&["--mode", "background", "--private", "notepad"].map(String::from)).unwrap();
        assert!(asks(&background, true), "Background gets the same box");
        for mode in ["dry-run", "guide"] {
            let a = runner::parse_args(&["--mode", mode].map(String::from)).unwrap();
            assert!(!asks(&a, true), "{mode} posts nothing, so nothing to confirm");
        }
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
            real(&runner::parse_args(&[]).unwrap(), None, false, 0, |_| {})
                .unwrap_err()
                .contains("Windows only")
        );
    }
}
