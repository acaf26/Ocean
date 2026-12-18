//! Consent before the first frame of a real run, as the Mac app's disclosure
//! screen (`Disclosure.Consent`): the user sees who receives the screen, text
//! and audio, and says yes before anything is captured. The answer is kept
//! per set of recipients in `~/.freefall/client-consent.json`: a run whose
//! recipients were all accepted before goes ahead, a new one (another model,
//! a hosted safety check) asks again. Everything staying on this computer
//! still needs the first yes.
//!
//! `--fake` runs send the fixture frame, never this computer's screen, and do
//! not ask.
//!
//! Drive mode (the real mouse and keyboard, Windows only) has its own
//! question, [`drive`]: asked on every run, answered by typing `drive` or
//! with `--drive-consent`, and never saved.

use std::collections::BTreeSet;
use std::io::{BufRead, IsTerminal, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// The file the accepted recipients live in, under `~/.freefall`.
pub const FILE: &str = "client-consent.json";

/// Shows the question and reads the answer; None when no one can answer.
pub type Ask = Box<dyn FnMut(&str) -> Option<String>>;

/// Names the recipients and asks for a yes, once per recipient set.
pub struct Gate {
    /// Where the accepted set is kept. None: nothing is remembered (no home).
    path: Option<PathBuf>,
    /// `--yes`: the user accepted on the command line.
    yes: bool,
    /// Shows the question and reads the answer. None: no one can answer
    /// (no terminal, end of input).
    ask: Ask,
    /// What is shared and how to stop, printed once the user said yes.
    sharing: Option<String>,
}

#[derive(Serialize, Deserialize, Default)]
struct Stored {
    accepted: BTreeSet<String>,
}

impl Gate {
    pub fn new(path: Option<PathBuf>, yes: bool, ask: Ask) -> Self {
        Gate {
            path,
            yes,
            ask,
            sharing: None,
        }
    }

    /// Print `line` (what is shared, how to stop) after the yes, not before
    /// the question.
    pub fn sharing(mut self, line: String) -> Self {
        self.sharing = Some(line);
        self
    }

    /// The gate of a real run in a terminal: `~/.freefall/client-consent.json`,
    /// the question on stderr and the answer from stdin.
    pub fn terminal(yes: bool) -> Self {
        Gate::new(default_path(), yes, Box::new(ask_terminal))
    }

    /// The recipients accepted so far; None before the first yes.
    fn accepted(&self) -> Option<BTreeSet<String>> {
        let text = std::fs::read_to_string(self.path.as_ref()?).ok()?;
        serde_json::from_str::<Stored>(&text).ok().map(|s| s.accepted)
    }

    fn remember(&self, accepted: BTreeSet<String>) -> Result<(), String> {
        let Some(path) = &self.path else { return Ok(()) };
        if let Some(dir) = path.parent() {
            create_private_dir(dir).map_err(|e| format!("cannot keep the consent in {}: {e}", dir.display()))?;
        }
        let text = serde_json::to_string_pretty(&Stored { accepted }).expect("a set of strings serializes");
        std::fs::write(path, text).map_err(|e| format!("cannot keep the consent in {}: {e}", path.display()))
    }

    /// Ok once the user accepted every name in `recipients` (now or on an
    /// earlier run); an error, and no frame, otherwise. `output` gets the
    /// line that says which way it went.
    pub fn check(&mut self, recipients: &[String], output: &mut dyn FnMut(String)) -> Result<(), String> {
        let before = self.accepted();
        let new: Vec<&String> = recipients
            .iter()
            .filter(|r| !before.as_ref().is_some_and(|a| a.contains(*r)))
            .collect();
        if before.is_some() && new.is_empty() {
            output("consent: accepted on an earlier run for these recipients".into());
            output_sharing(&self.sharing, output);
            return Ok(());
        }
        let whom = if recipients.is_empty() {
            "the brain on this computer; it names no hosted service".to_string()
        } else {
            recipients.join(", ")
        };
        if self.yes {
            output(format!("consent: accepted with --yes for {whom}"));
        } else {
            let changed = if before.is_some() {
                let names: Vec<&str> = new.iter().map(|s| s.as_str()).collect();
                format!(
                    " The recipients changed since you last accepted: {} is new.",
                    names.join(", ")
                )
            } else {
                String::new()
            };
            let question = format!(
                "Freefall sends your screen, the text you type and the text of the app you use to {whom}, \
                 while this run lasts.{changed} No screen is sent before you accept. \
                 Press Enter to accept, or type n and Enter to stop: "
            );
            let answer = (self.ask)(&question);
            let yes = answer.as_deref().is_some_and(|a| {
                let a = a.trim().to_ascii_lowercase();
                a.is_empty() || a == "y" || a == "yes"
            });
            if !yes {
                return Err(match answer {
                    None => "no screen sent: Freefall needs your yes before the first frame, and no one could \
                             answer (no terminal). Run it in a terminal, or add --yes to accept the recipients \
                             it names."
                        .into(),
                    Some(_) => "no screen sent: you did not accept".into(),
                });
            }
            output(format!("consent: accepted for {whom}"));
        }
        let mut accepted = before.unwrap_or_default();
        accepted.extend(recipients.iter().cloned());
        self.remember(accepted)?;
        output_sharing(&self.sharing, output);
        Ok(())
    }
}

/// The line that ends the Drive question: only the typed word counts.
pub const DRIVE_PROMPT: &str = "Type drive and press Enter to allow it for this run (anything else stops): ";

/// Drive refused: no typed `drive` and no `--drive-consent`.
pub const DRIVE_REFUSED: &str = "nothing done: Drive needs you to type drive (or pass --drive-consent)";

/// Consent to Drive mode (the real mouse and keyboard) for this run only.
/// Never written anywhere: the next run asks again. `--yes` has no part in
/// it, and nothing the brain sends reaches it.
///
/// Granted when `flag` (`--drive-consent`, as the macOS headless client) or
/// when the answer to `notice` plus [`DRIVE_PROMPT`], trimmed and in any
/// case, is exactly `drive`. Enter alone, `y`, `yes` or no one to answer
/// (no terminal) refuse. `output` gets the notice (with the flag: the notice
/// is still shown) and the line that says which way it went.
pub fn drive(
    flag: bool,
    notice: &str,
    ask: &mut dyn FnMut(&str) -> Option<String>,
    output: &mut dyn FnMut(String),
) -> Result<(), String> {
    if flag {
        output(notice.to_string());
        output("drive consent: given with --drive-consent".into());
        return Ok(());
    }
    let answer = ask(&format!("{notice}\n{DRIVE_PROMPT}"));
    match answer {
        Some(a) if a.trim().eq_ignore_ascii_case("drive") => {
            output("drive consent: typed for this run".into());
            Ok(())
        }
        Some(_) => Err(DRIVE_REFUSED.into()),
        None => Err(format!("{DRIVE_REFUSED}; no one could answer (no terminal)")),
    }
}

/// [`drive`] in a terminal: the question on stderr, the answer from stdin,
/// and the notice and outcome on stderr.
pub fn drive_terminal(flag: bool, notice: &str) -> Result<(), String> {
    drive(flag, notice, &mut ask_terminal, &mut |line| eprintln!("{line}"))
}

fn output_sharing(sharing: &Option<String>, output: &mut dyn FnMut(String)) {
    if let Some(line) = sharing {
        output(line.clone());
    }
}

/// `~/.freefall/client-consent.json`: the user's home, USERPROFILE first on
/// Windows (a HOME set by Git Bash or MSYS may point elsewhere), HOME first
/// everywhere else.
pub fn default_path() -> Option<PathBuf> {
    let order = if cfg!(windows) {
        ["USERPROFILE", "HOME"]
    } else {
        ["HOME", "USERPROFILE"]
    };
    let home = order
        .iter()
        .find_map(|name| std::env::var_os(name).filter(|h| !h.is_empty()))?;
    Some(Path::new(&home).join(".freefall").join(FILE))
}

fn create_private_dir(dir: &Path) -> std::io::Result<()> {
    if dir.is_dir() {
        return Ok(());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        std::fs::DirBuilder::new().recursive(true).mode(0o700).create(dir)
    }
    #[cfg(not(unix))]
    {
        std::fs::create_dir_all(dir)
    }
}

/// The question on stderr, the answer from stdin; None when stdin is not a
/// terminal (a menu entry, a pipe) or at end of input.
fn ask_terminal(question: &str) -> Option<String> {
    let stdin = std::io::stdin();
    if !stdin.is_terminal() {
        return None;
    }
    eprint!("{question}");
    let _ = std::io::stderr().flush();
    let mut line = String::new();
    match stdin.lock().read_line(&mut line) {
        Ok(0) | Err(_) => None,
        Ok(_) => Some(line),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::rc::Rc;

    fn dir(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("freefall-consent-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        d
    }

    fn names(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    /// A gate that answers `answers` in order and records each question.
    fn gate(path: &Path, yes: bool, answers: &[Option<&str>]) -> (Gate, Rc<RefCell<Vec<String>>>) {
        let asked = Rc::new(RefCell::new(Vec::new()));
        let log = asked.clone();
        let mut answers: Vec<Option<String>> = answers.iter().map(|a| a.map(String::from)).collect();
        answers.reverse();
        let ask = Box::new(move |q: &str| {
            log.borrow_mut().push(q.to_string());
            answers.pop().flatten()
        });
        (Gate::new(Some(path.to_path_buf()), yes, ask), asked)
    }

    #[test]
    fn enter_accepts_once_per_recipient_set_and_a_new_company_asks_again() {
        let d = dir("sets");
        let path = d.join(".freefall").join(FILE);
        let mut out = Vec::new();
        let (mut g, asked) = gate(&path, false, &[Some("\n"), Some("")]);
        g.check(&names(&["Anthropic"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 1);
        assert!(asked.borrow()[0].contains("to Anthropic"), "{:?}", asked.borrow());
        // The same set on a later run: no question.
        g.check(&names(&["Anthropic"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 1);
        // A hosted safety check adds OpenAI: ask again, naming what is new.
        g.check(&names(&["Anthropic", "OpenAI"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 2);
        assert!(asked.borrow()[1].contains("OpenAI is new"), "{:?}", asked.borrow());
        // A subset of what was accepted is covered.
        g.check(&names(&["OpenAI"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 2);
        assert!(out[0].starts_with("consent: accepted for Anthropic"), "{out:?}");
        assert!(out[1].contains("earlier run"), "{out:?}");
        let stored = std::fs::read_to_string(&path).unwrap();
        assert!(stored.contains("Anthropic") && stored.contains("OpenAI"), "{stored}");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(path.parent().unwrap()).unwrap().permissions().mode();
            assert_eq!(mode & 0o077, 0, "~/.freefall stays private");
        }
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn no_answer_or_a_no_sends_nothing_and_remembers_nothing() {
        let d = dir("refuse");
        let path = d.join(FILE);
        let (mut g, _) = gate(&path, false, &[None, Some("n\n")]);
        let err = g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap_err();
        assert!(err.starts_with("no screen sent") && err.contains("--yes"), "{err}");
        let err = g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap_err();
        assert_eq!(err, "no screen sent: you did not accept");
        assert!(!path.exists());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn everything_local_still_needs_the_first_yes() {
        let d = dir("local");
        let path = d.join(FILE);
        let (mut g, asked) = gate(&path, false, &[None]);
        assert!(g.check(&[], &mut |_| {}).is_err());
        assert!(asked.borrow()[0].contains("names no hosted service"));
        let (mut g, _) = gate(&path, false, &[Some("y\n")]);
        g.check(&[], &mut |_| {}).unwrap();
        let (mut g, asked) = gate(&path, false, &[]);
        g.check(&[], &mut |_| {}).unwrap();
        assert!(asked.borrow().is_empty(), "accepted once");
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn yes_on_the_command_line_accepts_without_asking_and_is_kept() {
        let d = dir("yes");
        let path = d.join(FILE);
        let (mut g, asked) = gate(&path, true, &[]);
        let mut out = Vec::new();
        g.check(&names(&["Google"]), &mut |l| out.push(l)).unwrap();
        assert!(asked.borrow().is_empty());
        assert_eq!(out, ["consent: accepted with --yes for Google"]);
        let (mut g, asked) = gate(&path, false, &[]);
        g.check(&names(&["Google"]), &mut |_| {}).unwrap();
        assert!(asked.borrow().is_empty());
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn a_corrupt_consent_file_asks_again_and_is_replaced() {
        let d = dir("corrupt");
        let path = d.join(FILE);
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(&path, b"{not json").unwrap();
        let (mut g, asked) = gate(&path, false, &[None]);
        assert!(g.check(&names(&["OpenAI"]), &mut |_| {}).is_err());
        assert_eq!(asked.borrow().len(), 1, "an unreadable file is no yes");
        let (mut g, _) = gate(&path, false, &[Some("")]);
        g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap();
        let (mut g, asked) = gate(&path, false, &[]);
        g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap();
        assert!(asked.borrow().is_empty(), "the new yes replaced it");
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn drive_needs_the_typed_word_or_the_flag_and_writes_no_file() {
        // drive() takes no path and no Gate: it has nowhere to keep a yes.
        let run = |flag: bool, answer: Option<&str>| {
            let asked = RefCell::new(Vec::new());
            let mut out = Vec::new();
            let mut ask = |q: &str| {
                asked.borrow_mut().push(q.to_string());
                answer.map(String::from)
            };
            let r = drive(flag, "NOTICE", &mut ask, &mut |l| out.push(l));
            (r, asked.into_inner(), out)
        };
        for yes in ["drive", "drive\n", "DRIVE ", " Drive\r\n"] {
            let (r, asked, out) = run(false, Some(yes));
            assert_eq!(r, Ok(()), "{yes:?}");
            assert_eq!(asked.len(), 1);
            assert!(
                asked[0].starts_with("NOTICE\n") && asked[0].ends_with(DRIVE_PROMPT),
                "{asked:?}"
            );
            assert_eq!(out, ["drive consent: typed for this run"]);
        }
        for no in ["", "\n", "y", "yes\n", "Y", "drive it", "drivee", "n"] {
            let (r, _, out) = run(false, Some(no));
            assert_eq!(r, Err(DRIVE_REFUSED.to_string()), "{no:?}");
            assert!(out.is_empty(), "{out:?}");
        }
        let (r, _, _) = run(false, None);
        assert!(r.unwrap_err().starts_with(DRIVE_REFUSED), "no terminal refuses");
        // The flag: no question, the notice still shown.
        let (r, asked, out) = run(true, None);
        assert_eq!(r, Ok(()));
        assert!(asked.is_empty());
        assert_eq!(out, ["NOTICE", "drive consent: given with --drive-consent"]);
    }

    #[test]
    fn the_sharing_line_comes_after_the_yes_only() {
        let d = dir("sharing");
        let path = d.join(FILE);
        let mut out = Vec::new();
        let (g, asked) = gate(&path, false, &[None, Some("")]);
        let mut g = g.sharing("Freefall is sharing your full screen".into());
        assert!(g.check(&names(&["OpenAI"]), &mut |l| out.push(l)).is_err());
        assert!(out.is_empty(), "{out:?}");
        assert!(asked.borrow()[0].contains("No screen is sent before you accept"));
        g.check(&names(&["OpenAI"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(
            out,
            ["consent: accepted for OpenAI", "Freefall is sharing your full screen"]
        );
        let _ = std::fs::remove_dir_all(&d);
    }
}
