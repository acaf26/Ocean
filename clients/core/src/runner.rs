//! The command line both client binaries share.
//!
//! ```text
//! freefall-windows --fake [--brain ws://127.0.0.1:8765/v1/session] [--text "..."]
//!                  [--mode dry-run|background|guide|drive] [--private NAME]
//!                  [--display N] [--seconds N] [--yes] [--drive-consent]
//! ```
//!
//! Dry-run is the default. `--fake` uses the fake backends (fixture frame,
//! scripted accessibility tree, input recorder): nothing on this machine is
//! captured or touched. Without `--fake` the OS backends are used once they
//! exist. A headless client denies every confirmation.
//!
//! Drive mode parses only for a binary that has it ([`parse_args_for`] with
//! [`Caps::drive`], the Windows client); [`parse_args`] refuses it (Linux).
//! Even then a run acts only with [`RunHooks::drive_consent`], which the
//! binary sets from its own per-run question (`consent::drive`), never from
//! `--yes` or anything the brain sends.

use std::time::{Duration, Instant};

use crate::backend::{Backends, Recorder};
use crate::consent;
use crate::disclosure;
use crate::fakes;
use crate::owner;
use crate::privacy::{CaptureScope, TargetBinding, private_display};
use crate::protocol::{BrainEvent, DEFAULT_BRAIN_URL, Mode};
use crate::safety::Confirmer;
use crate::session::{ANOTHER_FREEFALL, Client, ClientConfig, UserMonitor};
use crate::transport::{Transport, WsTransport};

#[derive(Debug, Clone, PartialEq)]
pub struct Args {
    pub brain: String,
    pub text: Option<String>,
    /// `--talk`: the request is spoken. The binary records the microphone
    /// until the user ends it and the brain transcribes it on this computer.
    pub talk: bool,
    pub mode: Mode,
    pub private: Option<String>,
    pub fake: bool,
    pub seconds: u64,
    /// Accept the recipients the run names without being asked (real runs
    /// ask in the terminal before the first frame).
    pub yes: bool,
    /// `--drive-consent`: Drive is allowed for this run without the typed
    /// question (the notice is still shown). Only with `--mode drive`, and
    /// read only by the binary's drive gate, never by the run itself.
    pub drive_consent: bool,
    /// `--display N`: the display a full-screen run shares (1 = primary, the
    /// default). Not with `--private`, which picks the target's display.
    pub display: Option<u32>,
}

/// What a client binary can do beyond the shared modes.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Caps {
    /// Drive mode (the real mouse and keyboard) after the binary's own
    /// per-run consent. Windows only.
    pub drive: bool,
}

/// The shared command line, Drive refused (the Linux client).
pub fn parse_args(args: &[String]) -> Result<Args, String> {
    parse_args_for(args, Caps::default())
}

/// The command line of a client that has `caps`.
pub fn parse_args_for(args: &[String], caps: Caps) -> Result<Args, String> {
    let mut a = Args {
        brain: DEFAULT_BRAIN_URL.into(),
        text: None,
        talk: false,
        mode: Mode::DryRun,
        private: None,
        fake: false,
        seconds: 30,
        yes: false,
        drive_consent: false,
        display: None,
    };
    let mut it = args.iter();
    while let Some(flag) = it.next() {
        let mut value = || it.next().cloned().ok_or(format!("{flag} needs a value"));
        match flag.as_str() {
            "--brain" => a.brain = value()?,
            "--text" => a.text = Some(value()?),
            "--talk" => a.talk = true,
            "--mode" => a.mode = Mode::parse(&value()?).ok_or("mode is dry-run, background, guide or drive")?,
            "--private" => a.private = Some(value()?),
            "--seconds" => a.seconds = value()?.parse().map_err(|_| "seconds must be a number")?,
            "--fake" => a.fake = true,
            "--yes" => a.yes = true,
            "--drive-consent" => a.drive_consent = true,
            "--display" => {
                a.display = Some(
                    value()?
                        .parse()
                        .ok()
                        .filter(|n| *n >= 1)
                        .ok_or("display is a number from 1 (1 is the primary display)")?,
                )
            }
            "--help" | "-h" => return Err(USAGE.into()),
            other => return Err(format!("unknown argument {other}\n{USAGE}")),
        }
    }
    // Drive was refused until (1) a consent flow existed and (2) the drive
    // fixes from the #55 review had run on a real Windows desktop. (1) is
    // met on Windows: the per-run typed consent (consent::drive) or
    // --drive-consent, never saved. (2) is still open: the fixes (held keys
    // released on Esc twice, takeover, a cut-short SendInput and exit;
    // takeover while a batch runs; drive input refused outside the target in
    // Private mode) are tested with fakes and on the windows-latest CI
    // desktop, not on a physical PC, a scaled display or a second monitor.
    // The Windows notice and clients/windows/README.md say so. Linux keeps
    // refusing Drive (no Caps::drive).
    if a.mode == Mode::Drive && !caps.drive {
        return Err("drive mode needs the app's consent flow, which this headless client does not have".into());
    }
    if a.display.is_some() && a.private.is_some() {
        return Err(format!(
            "--display is for full screen; --private picks the display its app is on\n{USAGE}"
        ));
    }
    if a.drive_consent && a.mode != Mode::Drive {
        return Err(format!("--drive-consent goes with --mode drive\n{USAGE}"));
    }
    // Background acts only on a bound app, and only --private binds one: a full
    // screen session would answer every acting line with no_target_app (#1155).
    if a.mode == Mode::Background && a.private.is_none() {
        return Err("background mode acts on one app: add --private APP, for example --private notepad".into());
    }
    if a.text.as_ref().is_some_and(|text| text.trim().is_empty()) {
        return Err("--text needs a non-empty request".into());
    }
    if a.talk && a.text.is_some() {
        return Err(format!("--talk speaks the request; leave out --text\n{USAGE}"));
    }
    Ok(a)
}

pub const USAGE: &str = "usage: --fake [--brain URL] [--text TEXT | --talk] [--mode dry-run|background|guide|drive] [--private NAME] \
     [--display N] [--seconds N] [--yes] [--drive-consent]  (drive: Windows only, asked on every run)";

/// The fake app instance `--private` binds to in fake runs.
pub const FAKE_TARGET: TargetBinding = TargetBinding {
    pid: 4242,
    start_time: 1,
};
const TASK_TIMEOUT: &str = "timed out before the task ended";
/// Brain errors that refuse the request itself: the model has no key, or a
/// scripted demo model was asked to act outside dry-run.
const REFUSED_REQUEST: [&str; 2] = ["missing_key", "dry_run_only"];
/// Brain errors that end a spoken request before any task: nothing was
/// heard, the recording was empty or too long, or it could not be
/// transcribed on this computer.
const REFUSED_TALK: [&str; 3] = ["audio", "audio_empty", "audio_busy"];
/// A `--talk` run on a binary that has no microphone.
pub const NO_MICROPHONE: &str = "this client has no microphone: type the request with --text";
/// What a run without `--text` prints: it captured nothing.
pub const NO_SCREEN_SENT: &str = "connected, no screen sent (no --text: connection check only)";
/// Printed for a brain this launch did not start: it holds no token we
/// gave it, so it cannot prove what it is.
pub const NOT_VERIFIED: &str = "brain not verified: this launch did not start the brain";

/// The binaries' exit code for a run: 0 when the task finished (or there was
/// no task, only a connection check), 3 when another Ocean's brain refused
/// the run, 1 with the reason on stderr otherwise.
/// Lines already went to stdout, so a failed task still shows its results.
pub fn exit_code(result: Result<(), String>) -> i32 {
    match result {
        Ok(()) => 0,
        Err(e) => {
            eprintln!("error: {e}");
            if e.starts_with(ANOTHER_FREEFALL) {
                ANOTHER_FREEFALL_EXIT
            } else {
                1
            }
        }
    }
}

/// The exit code when another Ocean's brain refused this run: the Start
/// menu entry tells the user to close that Ocean instead of starting a
/// second brain that cannot get the port.
pub const ANOTHER_FREEFALL_EXIT: i32 = 3;

pub fn main(client_name: &str, real: fn() -> Result<Backends, String>) -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let a = match parse_args(&args) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return 2;
        }
    };
    let backends = if a.fake {
        fakes::backends(a.private.as_ref().map(|_| FAKE_TARGET)).0
    } else {
        match real() {
            Ok(b) => b,
            Err(e) => {
                eprintln!("{e}");
                return 2;
            }
        }
    };
    let mut hooks = RunHooks::fake();
    if !a.fake {
        hooks.consent = Some(consent::Gate::terminal(a.yes));
    }
    exit_code(run_with_output(client_name, &a, backends, hooks, |line| {
        println!("{line}")
    }))
}

/// What an OS binary adds to [`run`]: the real Private-mode target and the
/// user-input monitor (low-level hooks on Windows).
pub struct RunHooks {
    /// The app instance `--private NAME` binds to.
    pub target: TargetBinding,
    /// User input from the OS monitor. The session owns it and polls it
    /// between brain messages and before every command (Esc twice stops
    /// everything, other input takes over).
    pub user_events: UserMonitor,
    /// The consent step before the first frame. None only for `--fake`
    /// runs, which send the fixture frame, never this computer's screen.
    pub consent: Option<consent::Gate>,
    /// The owner token of the brain this run started itself (Windows starts
    /// the bundled brain). None: the token a launcher put in the environment
    /// for this brain URL, if any (`owner::from_env`).
    pub owner_token: Option<String>,
    /// The binary's drive gate said yes for this run (`consent::drive`).
    /// A Drive run without it fails before connecting; it is the only thing
    /// that sets `drive_consent` in `session.create`.
    pub drive_consent: bool,
    /// Asks the user about a step that needs a confirmation (Windows: a
    /// Yes/No box). None: every such step is denied, as a headless client
    /// does. Only a binary that can really ask sets one.
    pub confirmer: Option<Box<dyn Confirmer>>,
    /// Runs once on a run with a request, after the recipients consent and
    /// before the first frame (Windows Drive: the terminal gets out of the
    /// way). Not on a connection check without `--text`.
    pub before_capture: Box<dyn FnMut()>,
    /// Push to talk (`--talk`): records the microphone until the user ends
    /// it. None: the binary has no microphone and `--talk` is refused.
    pub recorder: Option<Recorder>,
}

impl RunHooks {
    /// The hooks of a `--fake` run: the fake target, no user input, no
    /// consent step.
    pub fn fake() -> Self {
        RunHooks {
            target: FAKE_TARGET,
            user_events: Box::new(Vec::new),
            consent: None,
            owner_token: None,
            drive_consent: false,
            confirmer: None,
            before_capture: Box::new(|| {}),
            recorder: None,
        }
    }
}

/// Connect, send one request, answer the brain until the task ends or time is up.
/// A timeout or a task the brain stopped is an error; its lines are dropped
/// (the binaries use [`run_with_output`], which prints them first).
pub fn run(client_name: &str, a: &Args, backends: Backends) -> Result<Vec<String>, String> {
    run_with(client_name, a, backends, RunHooks::fake())
}

/// [`run`] with a real target and a user-input monitor.
pub fn run_with(client_name: &str, a: &Args, backends: Backends, hooks: RunHooks) -> Result<Vec<String>, String> {
    let mut lines = Vec::new();
    run_with_output(client_name, a, backends, hooks, |line| lines.push(line))?;
    Ok(lines)
}

/// [`run_with`] that hands each line to `output` as it comes, so command
/// results and replies stay visible even when the task fails.
pub fn run_with_output(
    client_name: &str,
    a: &Args,
    backends: Backends,
    mut hooks: RunHooks,
    mut output: impl FnMut(String),
) -> Result<(), String> {
    // Don't submit a task the client would abandon at once.
    if (a.text.is_some() || a.talk) && a.seconds == 0 {
        return Err(TASK_TIMEOUT.into());
    }
    if a.talk && hooks.recorder.is_none() {
        return Err(NO_MICROPHONE.into());
    }
    // Drive moves the real pointer: without the binary's per-run yes, nothing
    // connects. `--yes` and the brain have no part in it.
    if a.mode == Mode::Drive && !hooks.drive_consent {
        return Err("bad_command: drive needs consent".into());
    }
    let mut cfg = ClientConfig::new(client_name);
    cfg.drive_consent = a.mode == Mode::Drive && hooks.drive_consent;
    // A brain this launch started proves its token before anything is sent
    // (Session::start fails otherwise); any other brain is named unverified.
    cfg.owner_token = hooks.owner_token.clone().or_else(|| owner::from_env(&a.brain));
    let verified = cfg.owner_token.is_some();
    cfg.mode = a.mode;
    if let Some(n) = a.display {
        // Full screen on another display than the primary, checked before
        // anything connects.
        let displays = backends.capture.displays();
        if !displays.iter().any(|d| d.id == n) {
            let known: Vec<String> = displays
                .iter()
                .map(|d| format!("{} ({}x{})", d.id, d.width_pt.round(), d.height_pt.round()))
                .collect();
            return Err(format!("no display {n}: the displays are {}", known.join(", ")));
        }
        cfg.scope = CaptureScope::FullScreen { display: n };
    }
    if let Some(name) = &a.private {
        // Select once. Capture still checks the bound instance on every frame.
        let display = if cfg.platform.as_deref() == Some("windows") {
            match backends.capture.displays().as_slice() {
                [] => return Err("no display".into()),
                [only] => only.id,
                displays => private_display(hooks.target, displays, &backends.capture.windows())
                    .ok_or_else(|| format!("no visible window of {name:?} on any display"))?,
            }
        } else {
            1
        };
        cfg.scope = CaptureScope::Private {
            display,
            binding: hooks.target,
            name: name.clone(),
        };
    }
    let t = WsTransport::connect(&a.brain, Duration::from_secs(5))?;
    let mut c = Client::new(cfg, t, backends);
    c.set_user_monitor(hooks.user_events);
    if let Some(confirmer) = hooks.confirmer {
        c.set_confirmer(confirmer);
    }
    let created = c.start(Duration::from_secs(5))?;
    output(format!("session {} with {}", created.session, created.brain));
    if verified {
        output("brain verified: it is the brain this launch started".into());
    } else {
        output(format!("{NOT_VERIFIED} at {}", a.brain));
    }
    output(disclosure::line(&created, &disclosure::env_base_url));
    // No request, no frame: a bare launch (the Linux menu entry, the Windows
    // Start menu check) only checks the connection and sends no frame. The
    // binaries give such a run the fake backends, so no screen backend (on
    // Wayland, the screen-share dialog) is even opened.
    if a.text.is_none() && !a.talk {
        output(NO_SCREEN_SENT.into());
        return Ok(());
    }
    // Real runs: the user accepts the recipients before the first frame.
    if let Some(gate) = &mut hooks.consent {
        // A brain on another machine receives the screen itself.
        let mut recipients = disclosure::recipients(&created, &disclosure::env_base_url);
        recipients.extend(disclosure::brain_recipient(&a.brain));
        gate.check(&recipients, &mut output)?;
    }
    // A spoken request is recorded after the recipients are accepted and
    // before the terminal gets out of the way (Drive): the user ends the
    // recording there. Each chunk goes to the brain as it is recorded; a
    // read between chunks keeps the connection answered.
    if let Some(record) = hooks.recorder.as_mut().filter(|_| a.talk) {
        let mut bytes = 0usize;
        record(&mut |pcm| {
            bytes += pcm.len();
            c.send_audio(pcm)?;
            c.pump(Duration::from_millis(1)).map(|_| ())
        })?;
        output(format!("recorded {:.1} s", bytes as f64 / 48_000.0));
    }
    (hooks.before_capture)();
    let sent = c.capture_once()?;
    for line in log_lines("capture", c.log.drain(..)) {
        output(line);
    }
    if !sent {
        // A refused first capture (Private-mode plan or guard) used to leave
        // no trace: the run exited 0 with nothing on screen (#793).
        output("first capture sent no frame".into());
    }
    match &a.text {
        Some(text) => c.send_text(text)?,
        None => c.end_audio()?,
    }
    let start = Instant::now();
    let outcome = wait_for_task(&mut c, Duration::from_secs(a.seconds), || start.elapsed());
    // Exit: let go of anything the agent still holds (the Drop does it too,
    // for error paths; this one reports what was released).
    let released = c.release_input();
    for r in &c.results {
        output(format!(
            "{} ok={} {}",
            r.cmd_id,
            r.ok,
            r.error.as_deref().unwrap_or_default()
        ));
    }
    for s in &c.said {
        output(format!("say: {s}"));
    }
    if c.stopped() {
        output("stopped: Esc pressed twice".into());
    }
    if !released.is_empty() {
        output(format!("released: {}", released.join(", ")));
    }
    // Windows Background input refusals, one hint per command (public #900).
    for hint in c.refusal_hints() {
        output(hint);
    }
    // The rest of the session log: capture refusals, brain errors,
    // confirmations and release failures (public #907, #806).
    for line in log_lines("log", c.log.drain(..)) {
        output(line);
    }
    outcome
}

/// Session log lines for the terminal, each with `prefix`. A run whose
/// target stays hidden logs the same refusal on every capture, so repeats
/// in a row print once with a count.
pub fn log_lines(prefix: &str, log: impl IntoIterator<Item = String>) -> Vec<String> {
    let mut runs: Vec<(String, usize)> = Vec::new();
    for line in log {
        match runs.last_mut() {
            Some((last, n)) if *last == line => *n += 1,
            _ => runs.push((line, 1)),
        }
    }
    runs.into_iter()
        .map(|(line, n)| match n {
            1 => format!("{prefix}: {line}"),
            n => format!("{prefix}: {line} (x{n})"),
        })
        .collect()
}

/// Answer the brain until the task ends. `Ok` when it is done or the user
/// pressed Esc twice (their own stop, reported as a line); an error when the
/// brain stopped it or `budget` ran out. Polls take the remaining budget, so a
/// huge `--seconds` never overflows an `Instant`.
fn wait_for_task<T: Transport>(
    c: &mut Client<T>,
    budget: Duration,
    mut elapsed: impl FnMut() -> Duration,
) -> Result<(), String> {
    let mut last_frame = Duration::ZERO;
    let mut task = false; // the brain made a task of the request
    loop {
        let remaining = budget.saturating_sub(elapsed());
        if remaining.is_zero() {
            break;
        }
        c.poll_user()?;
        if c.stopped() {
            return Ok(());
        }
        let event = c.pump(remaining.min(Duration::from_millis(100)))?;
        if c.stopped() {
            return Ok(()); // Esc twice while a batch ran
        }
        task |= matches!(event, Some(BrainEvent::TaskUpdated(_)));
        match event {
            Some(BrainEvent::TaskUpdated(t)) => match t.state.as_str() {
                "done" => return Ok(()),
                "stopped" => return Err("task stopped".into()),
                _ => {}
            },
            // The brain refused the request before any task existed: no task
            // will ever end, so stop now with its words instead of waiting
            // out --seconds and saying "timed out".
            Some(BrainEvent::Error(e)) if REFUSED_REQUEST.contains(&e.code.as_str()) => return Err(e.message),
            // A spoken request that never became a task: say why now.
            Some(BrainEvent::Error(e)) if REFUSED_TALK.contains(&e.code.as_str()) && !task => {
                return Err(e.message);
            }
            _ => {}
        }
        // A read can cross both the refresh interval and the task timeout.
        let now = elapsed();
        if now >= budget {
            break;
        }
        if now.saturating_sub(last_frame) >= Duration::from_secs(1) {
            c.capture_once()?;
            last_frame = elapsed();
        }
    }
    Err(TASK_TIMEOUT.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn log_lines_prefix_each_line_and_count_repeats() {
        // public #907: a hidden Private-mode target logs one refusal per
        // capture; the exit print says it once with a count.
        let log = [
            "no frame: NoTargetWindow",
            "no frame: NoTargetWindow",
            "brain error x: y",
            "no frame: NoTargetWindow",
        ];
        assert_eq!(
            log_lines("log", log.map(String::from)),
            [
                "log: no frame: NoTargetWindow (x2)",
                "log: brain error x: y",
                "log: no frame: NoTargetWindow",
            ]
        );
        assert!(log_lines("capture", Vec::new()).is_empty());
    }

    #[test]
    fn a_session_with_an_owner_token_needs_the_brains_matching_proof() {
        use crate::protocol::{encode, ev};
        use crate::transport::{Incoming, mem_pair};
        use serde_json::{Value, json};

        let token = "k".repeat(64);
        // `answer`: what the brain puts in owner_proof for the nonce it got.
        let start = |answer: fn(&str, &str) -> Option<String>| {
            let (transport, mut brain) = mem_pair();
            let brain_token = token.clone();
            let brain_side = std::thread::spawn(move || {
                let Ok(Some(Incoming::Text(create))) = brain.recv(Duration::from_secs(5)) else {
                    panic!("no session.create");
                };
                let create: Value = serde_json::from_str(&create).unwrap();
                let data = &create["data"];
                let nonce = data["owner_nonce"].as_str().unwrap().to_string();
                assert_eq!(nonce.len(), 64);
                assert_eq!(
                    data["owner_proof"].as_str().unwrap(),
                    owner::proof(&brain_token, owner::Role::App, &nonce),
                    "the client proves the token, never sends it"
                );
                assert!(!create.to_string().contains(&brain_token));
                let mut created = json!({"session": "s_1", "brain": "test"});
                if let Some(p) = answer(&brain_token, &nonce) {
                    created["owner_proof"] = p.into();
                }
                brain
                    .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                    .unwrap();
            });
            let mut cfg = ClientConfig::new("test");
            cfg.owner_token = Some(token.clone());
            let mut c = Client::new(cfg, transport, fakes::backends(None).0);
            let result = c.start(Duration::from_secs(5)).map(|_| ());
            brain_side.join().unwrap();
            result
        };
        assert_eq!(start(|t, n| Some(owner::proof(t, owner::Role::Brain, n))), Ok(()));
        let not_ours = Err(crate::session::NOT_OURS.to_string());
        assert_eq!(start(|_, _| None), not_ours, "a brain without the token");
        // The app's proof sent back (a replay) is not the brain's.
        assert_eq!(start(|t, n| Some(owner::proof(t, owner::Role::App, n))), not_ours);
    }

    #[test]
    fn nothing_the_brain_sends_before_its_proof_is_acted_on() {
        use crate::protocol::{encode, ev};
        use crate::transport::{Incoming, mem_pair};
        use serde_json::{Value, json};

        let token = "k".repeat(64);
        let (transport, mut brain) = mem_pair();
        let brain_token = token.clone();
        let brain_side = std::thread::spawn(move || {
            let Ok(Some(Incoming::Text(create))) = brain.recv(Duration::from_secs(5)) else {
                panic!("no session.create");
            };
            let create: Value = serde_json::from_str(&create).unwrap();
            let nonce = create["data"]["owner_nonce"].as_str().unwrap().to_string();
            // Before session.created: a click, an element query and a
            // confirmation. A brain that is not ours must not get any of them run.
            let click = json!({"cmds": [{"cmd_id": "c_1", "line": "click 10 10", "mode": "background"}]});
            brain
                .send_text(encode(ev::COMMANDS, Some("s_1"), 0.0, 1, &click))
                .unwrap();
            let query = json!({"query_id": "q_1"});
            brain
                .send_text(encode(ev::AX_QUERY, Some("s_1"), 0.0, 2, &query))
                .unwrap();
            let confirm = json!({"confirm_id": "k_1", "summary": "send it", "countdown_s": 5.0});
            brain
                .send_text(encode(ev::CONFIRM_REQUEST, Some("s_1"), 0.0, 3, &confirm))
                .unwrap();
            let proof = owner::proof(&brain_token, owner::Role::Brain, &nonce);
            let created = json!({"session": "s_1", "brain": "test", "owner_proof": proof});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 4, &created))
                .unwrap();
            // Everything the client sent after its session.create.
            let mut sent = Vec::new();
            while let Ok(Some(Incoming::Text(t))) = brain.recv(Duration::from_millis(300)) {
                sent.push(t);
            }
            sent
        });
        let (backends, h) = fakes::backends(Some(FAKE_TARGET));
        let mut cfg = ClientConfig::new("test");
        cfg.owner_token = Some(token);
        cfg.mode = Mode::Background;
        cfg.confirm = crate::safety::ConfirmPolicy::Approve;
        let mut c = Client::new(cfg, transport, backends);
        let created = c.start(Duration::from_secs(5)).unwrap();
        assert_eq!(created.session, "s_1");
        drop(c);
        let sent = brain_side.join().unwrap();
        assert!(sent.is_empty(), "nothing went back to the brain: {sent:?}");
        assert!(h.posted.borrow().is_empty(), "no input was posted");
        assert!(h.ax_reads.borrow().is_empty(), "no element table was read");
    }

    #[test]
    fn a_brain_that_serves_another_freefall_is_named_plainly() {
        use crate::session::ANOTHER_FREEFALL;
        assert_eq!(exit_code(Err(ANOTHER_FREEFALL.into())), ANOTHER_FREEFALL_EXIT);
        assert_eq!(exit_code(Err("cannot reach the brain: refused".into())), 1);
    }

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    /// What a stub brain received: frames, and the kinds of text messages.
    struct Received {
        frames: usize,
        /// Push to talk: the PCM of every audio frame, in order.
        audio: Vec<u8>,
        kinds: Vec<String>,
        /// The data of each session.create.
        creates: Vec<serde_json::Value>,
        /// The data of each confirm.reply.
        replies: Vec<serde_json::Value>,
    }

    /// A WebSocket brain on a free loopback port that answers
    /// `session.created` with `created` and ends any task at once.
    fn stub_brain(created: serde_json::Value) -> (String, std::thread::JoinHandle<Received>) {
        stub_brain_asking(created, false)
    }

    /// [`stub_brain`] that, with `ask`, answers the request with a
    /// `confirm.request` and ends the task once the reply arrives.
    fn stub_brain_asking(created: serde_json::Value, ask: bool) -> (String, std::thread::JoinHandle<Received>) {
        use crate::protocol::{encode, ev};
        use tungstenite::Message;

        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("ws://{}/v1/session", listener.local_addr().unwrap());
        let handle = std::thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let mut ws = tungstenite::accept(stream).unwrap();
            let mut got = Received {
                frames: 0,
                audio: Vec::new(),
                kinds: Vec::new(),
                creates: Vec::new(),
                replies: Vec::new(),
            };
            while let Ok(msg) = ws.read() {
                match msg {
                    Message::Binary(b) if b.first() == Some(&2) => got.audio.extend_from_slice(&b[13..]),
                    Message::Binary(_) => got.frames += 1,
                    Message::Text(text) => {
                        let v: serde_json::Value = serde_json::from_str(&text).unwrap();
                        let kind = v["type"].as_str().unwrap_or_default().to_string();
                        if kind == ev::SESSION_CREATE {
                            got.creates.push(v["data"].clone());
                        }
                        let done = || {
                            let task = serde_json::json!({"task_id": 1, "state": "done", "title": "t"});
                            Some(encode(ev::TASK_UPDATED, Some("s_1"), 1.0, 2, &task))
                        };
                        let reply = match kind.as_str() {
                            ev::SESSION_CREATE => Some(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created)),
                            ev::INPUT_TEXT_APPEND if ask => {
                                let req = serde_json::json!({"confirm_id": "k1", "summary": "press return", "countdown_s": 60});
                                Some(encode(ev::CONFIRM_REQUEST, Some("s_1"), 1.0, 2, &req))
                            }
                            ev::CONFIRM_REPLY => {
                                got.replies.push(v["data"].clone());
                                done()
                            }
                            ev::INPUT_TEXT_APPEND => {
                                let task = serde_json::json!({"task_id": 1, "state": "done", "title": "t"});
                                Some(encode(ev::TASK_UPDATED, Some("s_1"), 1.0, 2, &task))
                            }
                            // Push to talk: silence is refused as the brain refuses it.
                            ev::INPUT_AUDIO_END if got.audio.iter().all(|b| *b == 0) => {
                                let error = serde_json::json!({"code": "audio", "message": "No speech heard"});
                                Some(encode(ev::ERROR, Some("s_1"), 1.0, 2, &error))
                            }
                            ev::INPUT_AUDIO_END => done(),
                            _ => None,
                        };
                        got.kinds.push(kind);
                        if let Some(reply) = reply {
                            ws.send(Message::text(reply)).unwrap();
                        }
                    }
                    Message::Close(_) => break,
                    _ => {}
                }
            }
            got
        });
        (url, handle)
    }

    fn anthropic_brain() -> serde_json::Value {
        serde_json::json!({
            "session": "s_1", "brain": "freefall/0.2",
            "provider": "anthropic:claude-sonnet-5", "decider": "local", "stt": "off", "voice_local": false
        })
    }

    /// The hooks of a real run, with a consent gate that answers `answers`
    /// in order and records each question.
    fn real_hooks(
        path: &std::path::Path,
        answers: &[Option<&str>],
    ) -> (RunHooks, std::rc::Rc<std::cell::RefCell<Vec<String>>>) {
        let asked = std::rc::Rc::new(std::cell::RefCell::new(Vec::new()));
        let log = asked.clone();
        let mut answers: Vec<Option<String>> = answers.iter().rev().map(|a| a.map(String::from)).collect();
        let gate = consent::Gate::new(
            Some(path.to_path_buf()),
            false,
            Box::new(move |q: &str| {
                log.borrow_mut().push(q.to_string());
                answers.pop().flatten()
            }),
        );
        let hooks = RunHooks {
            consent: Some(gate),
            ..RunHooks::fake()
        };
        (hooks, asked)
    }

    fn consent_file(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("freefall-runner-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        dir.join(consent::FILE)
    }

    #[test]
    fn a_bare_launch_connects_and_sends_no_frame() {
        // The Linux menu entry runs `freefall` with no arguments: it used to
        // send one full-screen frame before looking at --text.
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args(&s(&["--brain", &url])).unwrap();
        let path = consent_file("bare");
        let (hooks, asked) = real_hooks(&path, &[]);
        let mut out = Vec::new();
        run_with_output("test", &a, fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert_eq!(got.frames, 0, "{out:?}");
        assert_eq!(got.kinds, [crate::protocol::ev::SESSION_CREATE]);
        assert!(
            out.iter().any(|l| l.starts_with("connected, no screen sent")),
            "{out:?}"
        );
        assert!(asked.borrow().is_empty(), "nothing to consent to");
    }

    /// A recorder that hands over `chunks` and ends, counting its runs.
    fn recorder(chunks: Vec<Vec<u8>>) -> (Recorder, std::rc::Rc<std::cell::RefCell<usize>>) {
        let runs = std::rc::Rc::new(std::cell::RefCell::new(0));
        let seen = runs.clone();
        let record: Recorder = Box::new(move |sink| {
            *seen.borrow_mut() += 1;
            chunks.iter().try_for_each(|c| sink(c))
        });
        (record, runs)
    }

    #[test]
    fn a_spoken_request_is_recorded_after_the_yes_and_sent_as_audio_then_ended() {
        let path = consent_file("talk");
        let args = |url: &str| parse_args(&s(&["--brain", url, "--talk", "--seconds", "5"])).unwrap();
        assert!(
            parse_args(&s(&["--talk", "--text", "hi"])).is_err(),
            "one request, typed or spoken"
        );

        // No yes to the recipients: the microphone is never opened.
        let (url, brain) = stub_brain(anthropic_brain());
        let (mut hooks, _) = real_hooks(&path, &[None]);
        let (record, runs) = recorder(vec![vec![1, 0, 2, 0]]);
        hooks.recorder = Some(record);
        let err = run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        let got = brain.join().unwrap();
        assert!(err.starts_with("no screen sent"), "{err}");
        assert_eq!((*runs.borrow(), got.audio.len(), got.frames), (0, 0, 0));

        // Yes: every chunk goes out in order, then the frame, then the end.
        let (url, brain) = stub_brain(anthropic_brain());
        let (mut hooks, _) = real_hooks(&path, &[Some("\n")]);
        let (record, runs) = recorder(vec![vec![1, 0, 2, 0], vec![3, 0]]);
        hooks.recorder = Some(record);
        let mut out = Vec::new();
        run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert_eq!(*runs.borrow(), 1);
        assert_eq!(got.audio, [1, 0, 2, 0, 3, 0]);
        assert_eq!(got.frames, 1, "{out:?}");
        assert_eq!(
            got.kinds.last().map(String::as_str),
            Some(crate::protocol::ev::INPUT_AUDIO_END)
        );
        assert!(!got.kinds.iter().any(|k| k == crate::protocol::ev::INPUT_TEXT_APPEND));
        assert!(out.iter().any(|l| l.starts_with("recorded 0.0 s")), "{out:?}");

        // Nothing heard: the brain's words at once, not a timeout.
        let (url, brain) = stub_brain(anthropic_brain());
        let (mut hooks, _) = real_hooks(&path, &[Some("\n")]);
        hooks.recorder = Some(recorder(vec![vec![0; 4800]]).0);
        let err = run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        brain.join().unwrap();
        assert_eq!(err, "No speech heard");

        // A binary without a microphone refuses --talk before connecting.
        let (hooks, _) = real_hooks(&path, &[Some("\n")]);
        let a = parse_args(&s(&["--brain", "ws://127.0.0.1:9/v1/session", "--talk"])).unwrap();
        let err = run_with_output("test", &a, fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        assert_eq!(err, NO_MICROPHONE);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_real_run_names_the_recipients_and_waits_for_a_yes_before_the_first_frame() {
        let path = consent_file("ask");
        let args = |url: &str| parse_args(&s(&["--brain", url, "--text", "hi", "--seconds", "5"])).unwrap();

        // No one answers (no terminal): no frame, no request.
        let (url, brain) = stub_brain(anthropic_brain());
        let (hooks, asked) = real_hooks(&path, &[None]);
        let err = run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        let got = brain.join().unwrap();
        assert!(err.starts_with("no screen sent"), "{err}");
        assert_eq!(got.frames, 0);
        assert_eq!(got.kinds, [crate::protocol::ev::SESSION_CREATE]);
        assert!(asked.borrow()[0].contains("to Anthropic"), "{:?}", asked.borrow());
        assert!(!path.exists());

        // Enter: the frame and the request go out, and the yes is kept.
        let (url, brain) = stub_brain(anthropic_brain());
        let (hooks, _) = real_hooks(&path, &[Some("\n")]);
        let mut out = Vec::new();
        run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert!(got.frames >= 1, "{out:?}");
        assert!(out.contains(&"consent: accepted for Anthropic".to_string()), "{out:?}");

        // The same recipients on the next run: no question.
        let (url, brain) = stub_brain(anthropic_brain());
        let (hooks, asked) = real_hooks(&path, &[]);
        run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap();
        assert!(brain.join().unwrap().frames >= 1);
        assert!(asked.borrow().is_empty());

        // A hosted safety check adds OpenAI: ask again before any frame.
        let mut more = anthropic_brain();
        more["decider"] = "openai:gpt-6-luna".into();
        let (url, brain) = stub_brain(more);
        let (hooks, asked) = real_hooks(&path, &[Some("n\n")]);
        let err = run_with_output("test", &args(&url), fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        assert_eq!(err, "no screen sent: you did not accept");
        assert_eq!(brain.join().unwrap().frames, 0);
        assert!(asked.borrow()[0].contains("OpenAI is new"), "{:?}", asked.borrow());
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn yes_is_a_flag() {
        assert!(parse_args(&s(&["--yes"])).unwrap().yes);
        assert!(!parse_args(&s(&[])).unwrap().yes);
    }

    #[test]
    fn a_refused_request_ends_at_once_with_the_brains_words() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;

        let cases = [
            (
                "freefall-windows/0.2",
                "missing_key",
                "No key for OpenRouter. Run setx OPENROUTER_API_KEY <your key> in a terminal, then start Ocean again.",
            ),
            (
                "freefall-linux/0.2",
                "missing_key",
                "No key for OpenRouter. Run export OPENROUTER_API_KEY=<your key>, then start Ocean from that terminal.",
            ),
            (
                "freefall-linux/0.2",
                "dry_run_only",
                "The demo model only runs in dry run.",
            ),
        ];
        for (client, code, message) in cases {
            let (transport, mut brain) = mem_pair();
            let mut c = Client::new(ClientConfig::new(client), transport, fakes::backends(None).0);
            let created = json!({"session": "s_1", "brain": "test"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                .unwrap();
            c.start(Duration::from_secs(1)).unwrap();
            let error = json!({"code": code, "message": message});
            brain.send_text(encode(ev::ERROR, Some("s_1"), 1.0, 2, &error)).unwrap();
            // The clock stands still for a few reads: without the fix the
            // loop waits out the whole budget and says "timed out".
            let budget = Duration::from_secs(30);
            let mut clock = [0, 0, 0, 0].into_iter().map(Duration::from_secs);
            let outcome = wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget));
            assert_eq!(outcome, Err(message.to_string()), "{client} {code}");
        }
    }

    #[test]
    fn refresh_only_while_the_task_is_pending() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;

        let check = |states: &[&str], seconds, expected, frames| {
            let (transport, mut brain) = mem_pair();
            let (backends, h) = fakes::backends(Some(FAKE_TARGET));
            let mut cfg = ClientConfig::new("test");
            cfg.scope = CaptureScope::Private {
                display: 1,
                binding: FAKE_TARGET,
                name: "Fixture".into(),
            };
            let mut c = Client::new(cfg, transport, backends);
            let created = json!({"session": "s_1", "brain": "test"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                .unwrap();
            c.start(Duration::from_secs(1)).unwrap();
            c.capture_once().unwrap();
            for (i, state) in states.iter().enumerate() {
                let task = json!({"task_id": 1, "state": state, "title": "test"});
                brain
                    .send_text(encode(ev::TASK_UPDATED, Some("s_1"), 1.0, i as u64 + 2, &task))
                    .unwrap();
            }
            // The first read reaches the one-second refresh boundary.
            let budget = Duration::from_secs(seconds);
            let mut clock = [0, 1, 1, 1].into_iter().map(Duration::from_secs);
            let outcome = wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget));
            assert_eq!(outcome, expected);
            assert_eq!(*h.grabs.borrow(), frames);
            assert_eq!(h.ax_reads.borrow().len(), frames as usize);
        };
        check(&["done"], u64::MAX, Ok(()), 1);
        check(&["stopped"], 2, Err("task stopped".into()), 1);
        check(&["active"], 1, Err(TASK_TIMEOUT.into()), 1);
        check(&["active", "done"], 2, Ok(()), 2);
    }

    #[test]
    fn before_capture_runs_once_after_consent_and_before_the_first_frame() {
        use std::cell::RefCell;
        use std::rc::Rc;
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args(&s(&["--brain", &url, "--text", "hi", "--seconds", "5"])).unwrap();
        let path = consent_file("before-capture");
        let order = Rc::new(RefCell::new(Vec::new()));
        let asked = order.clone();
        let gate = consent::Gate::new(
            Some(path.clone()),
            false,
            Box::new(move |_: &str| {
                asked.borrow_mut().push("consent".to_string());
                Some("\n".into())
            }),
        );
        let (backends, h) = fakes::backends(None);
        let (seen, grabs) = (order.clone(), h.grabs.clone());
        let hooks = RunHooks {
            consent: Some(gate),
            before_capture: Box::new(move || seen.borrow_mut().push(format!("before, {} frames", grabs.borrow()))),
            ..RunHooks::fake()
        };
        run_with_output("test", &a, backends, hooks, |_| {}).unwrap();
        assert!(brain.join().unwrap().frames >= 1);
        assert_eq!(*order.borrow(), ["consent", "before, 0 frames"]);
        let _ = std::fs::remove_dir_all(path.parent().unwrap());

        // A connection check (no --text) never runs it.
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args(&s(&["--brain", &url])).unwrap();
        let ran = Rc::new(RefCell::new(0));
        let count = ran.clone();
        let hooks = RunHooks {
            before_capture: Box::new(move || *count.borrow_mut() += 1),
            ..RunHooks::fake()
        };
        run_with_output("test", &a, fakes::backends(None).0, hooks, |_| {}).unwrap();
        brain.join().unwrap();
        assert_eq!(*ran.borrow(), 0);
    }

    #[test]
    fn a_hooks_confirmer_asks_the_user_and_without_one_the_step_is_denied() {
        // The user says No in the confirmer: the reply carries it.
        let (url, brain) = stub_brain_asking(anthropic_brain(), true);
        let a = parse_args(&s(&["--brain", &url, "--text", "hi", "--seconds", "5"])).unwrap();
        let asker = fakes::FakeConfirmer::answering(&[Some(false)]);
        let hooks = RunHooks {
            confirmer: Some(Box::new(asker.clone())),
            ..RunHooks::fake()
        };
        let mut out = Vec::new();
        run_with_output("test", &a, fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert_eq!(
            asker.asked.borrow()[0].0,
            "press return",
            "the session asked the hooks' confirmer"
        );
        assert_eq!(
            got.replies,
            [serde_json::json!({"confirm_id": "k1", "approved": false})]
        );
        assert!(
            out.contains(&"log: confirm false: press return (no)".to_string()),
            "{out:?}"
        );

        // No confirmer (every headless run): denied at once, as before.
        let (url, brain) = stub_brain_asking(anthropic_brain(), true);
        let a = Args { brain: url, ..a };
        let mut out = Vec::new();
        run_with_output("test", &a, fakes::backends(None).0, RunHooks::fake(), |l| out.push(l)).unwrap();
        assert_eq!(brain.join().unwrap().replies[0]["approved"], false);
        assert!(out.contains(&"log: confirm false: press return".to_string()), "{out:?}");
    }

    const DRIVE: Caps = Caps { drive: true };

    #[test]
    fn drive_without_the_gates_yes_connects_to_nothing() {
        // --yes accepts recipients only: it is no drive consent.
        let a = parse_args_for(&s(&["--mode", "drive", "--yes", "--text", "hi"]), DRIVE).unwrap();
        assert!(a.yes && !a.drive_consent);
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("ws://{}/v1/session", listener.local_addr().unwrap());
        let a = Args { brain: url, ..a };
        let path = consent_file("drive-no");
        let (hooks, asked) = real_hooks(&path, &[Some("\n")]);
        let (backends, h) = fakes::backends(None);
        let err = run_with_output("test", &a, backends, hooks, |_| {}).unwrap_err();
        assert_eq!(err, "bad_command: drive needs consent");
        listener.set_nonblocking(true).unwrap();
        assert!(listener.accept().is_err(), "nothing connected to the brain");
        assert!(asked.borrow().is_empty(), "no recipients question either");
        assert!(h.posted.borrow().is_empty() && *h.grabs.borrow() == 0);
        // Even --drive-consent on the command line is only the binary's
        // gate's input: the run itself needs RunHooks::drive_consent.
        let a = parse_args_for(&s(&["--mode", "drive", "--drive-consent", "--text", "hi"]), DRIVE).unwrap();
        assert!(a.drive_consent);
        let a = Args {
            brain: format!("ws://{}/v1/session", listener.local_addr().unwrap()),
            ..a
        };
        let (hooks, _) = real_hooks(&path, &[]);
        assert!(run_with_output("test", &a, fakes::backends(None).0, hooks, |_| {}).is_err());
        assert!(listener.accept().is_err(), "nothing connected to the brain");
    }

    #[test]
    fn drive_with_the_gates_yes_says_so_in_session_create_and_still_asks_for_recipients() {
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args_for(
            &s(&["--brain", &url, "--mode", "drive", "--text", "hi", "--seconds", "5"]),
            DRIVE,
        )
        .unwrap();
        let path = consent_file("drive-yes");
        let (hooks, asked) = real_hooks(&path, &[Some("\n")]);
        let hooks = RunHooks {
            drive_consent: true,
            ..hooks
        };
        let mut out = Vec::new();
        run_with_output("test", &a, fakes::backends(None).0, hooks, |l| out.push(l)).unwrap();
        let got = brain.join().unwrap();
        assert_eq!(got.creates.len(), 1);
        assert_eq!(got.creates[0]["mode"], "drive");
        assert_eq!(got.creates[0]["drive_consent"], true);
        assert_eq!(asked.borrow().len(), 1, "the recipients question is still asked");
        assert!(asked.borrow()[0].contains("to Anthropic"), "{:?}", asked.borrow());
        assert!(got.frames >= 1, "{out:?}");

        // Recipients refused after the drive yes: no frame.
        let (url, brain) = stub_brain(anthropic_brain());
        let a = Args { brain: url, ..a };
        let (hooks, _) = real_hooks(&consent_file("drive-yes-no"), &[Some("n\n")]);
        let hooks = RunHooks {
            drive_consent: true,
            ..hooks
        };
        let err = run_with_output("test", &a, fakes::backends(None).0, hooks, |_| {}).unwrap_err();
        assert_eq!(err, "no screen sent: you did not accept");
        assert_eq!(brain.join().unwrap().frames, 0);
        let _ = std::fs::remove_dir_all(path.parent().unwrap());

        // A dry-run never says drive_consent, whatever the hooks hold.
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args(&s(&["--brain", &url])).unwrap();
        let hooks = RunHooks {
            drive_consent: true,
            ..RunHooks::fake()
        };
        run_with_output("test", &a, fakes::backends(None).0, hooks, |_| {}).unwrap();
        let got = brain.join().unwrap();
        assert_eq!(got.creates[0]["mode"], "dry-run");
        assert!(got.creates[0].get("drive_consent").is_none(), "{:?}", got.creates[0]);
    }

    #[test]
    fn drive_parses_only_with_the_drive_capability() {
        assert!(parse_args(&s(&["--mode", "drive"])).is_err());
        assert!(parse_args(&s(&["--mode", "drive", "--drive-consent"])).is_err());
        let a = parse_args_for(&s(&["--mode", "drive"]), DRIVE).unwrap();
        assert_eq!((a.mode, a.drive_consent), (Mode::Drive, false));
        assert!(
            parse_args_for(&s(&["--mode", "drive", "--drive-consent"]), DRIVE)
                .unwrap()
                .drive_consent
        );
        for other in [&["--drive-consent"][..], &["--mode", "dry-run", "--drive-consent"]] {
            let err = parse_args_for(&s(other), DRIVE).unwrap_err();
            assert!(err.starts_with("--drive-consent goes with --mode drive"), "{err}");
        }
        assert!(USAGE.contains("drive") && USAGE.contains("--drive-consent"));
    }

    #[test]
    fn display_is_a_full_screen_choice_checked_before_connecting() {
        assert_eq!(parse_args(&s(&["--display", "2"])).unwrap().display, Some(2));
        assert_eq!(parse_args(&s(&[])).unwrap().display, None);
        for bad in ["0", "x", "-1", ""] {
            let err = parse_args(&s(&["--display", bad])).unwrap_err();
            assert!(err.starts_with("display is a number from 1"), "{bad:?}: {err}");
        }
        let err = parse_args(&s(&["--display", "2", "--private", "notepad"])).unwrap_err();
        assert!(err.starts_with("--display is for full screen"), "{err}");
        assert!(USAGE.contains("--display N"));
        // The fake capture has display 1 only: --display 2 names what there is
        // and connects to nothing.
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("ws://{}/v1/session", listener.local_addr().unwrap());
        let a = parse_args(&s(&["--brain", &url, "--display", "2", "--text", "hi"])).unwrap();
        let err = run_with_output("test", &a, fakes::backends(None).0, RunHooks::fake(), |_| {}).unwrap_err();
        assert_eq!(err, "no display 2: the displays are 1 (1280x800)");
        listener.set_nonblocking(true).unwrap();
        assert!(listener.accept().is_err(), "nothing connected to the brain");
        // --display 1 is the default made explicit.
        let (url, brain) = stub_brain(anthropic_brain());
        let a = parse_args(&s(&["--brain", &url, "--display", "1"])).unwrap();
        run_with_output("test", &a, fakes::backends(None).0, RunHooks::fake(), |_| {}).unwrap();
        assert_eq!(brain.join().unwrap().creates[0]["displays"][0]["id"], 1);
    }

    #[test]
    fn dry_run_is_the_default_and_drive_is_refused_without_the_drive_capability() {
        let a = parse_args(&s(&["--fake", "--text", "hi"])).unwrap();
        assert_eq!(
            (a.mode, a.fake, a.brain.as_str()),
            (Mode::DryRun, true, DEFAULT_BRAIN_URL)
        );
        assert!(parse_args(&s(&["--text", "  "])).is_err());
        assert!(parse_args(&s(&["--mode", "drive"])).is_err());
        assert!(
            parse_args(&s(&["--mode", "background"]))
                .unwrap_err()
                .contains("--private"),
            "full screen binds no app, so background could never act"
        );
        for mode in ["dry-run", "guide"] {
            assert!(parse_args(&s(&["--mode", mode])).is_ok(), "{mode} needs no --private");
        }
        assert!(parse_args(&s(&["--mode"])).is_err());
        assert!(parse_args(&s(&["--bogus"])).is_err());
        assert_eq!(
            parse_args(&s(&["--mode", "background", "--private", "FixtureApp"]))
                .unwrap()
                .private
                .as_deref(),
            Some("FixtureApp")
        );
    }
}
