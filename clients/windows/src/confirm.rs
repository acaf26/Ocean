//! The words of the Yes/No box that asks the user about one step (a
//! `confirm.request`), and what happens after a Yes; pure and tested on any
//! OS. The box itself is `win::confirm`. The brain's summary is data: it is
//! shown, cleaned and cut, never interpreted.

use std::time::Duration;

/// The box's title.
pub const TITLE: &str = "Freefall: allow this step?";

/// The most characters of the brain's summary the box shows.
pub const MAX_SUMMARY: usize = 300;

/// Characters that change how text around them is drawn without showing
/// themselves (direction overrides and isolates, zero-width marks): a
/// summary could use them to make the step look like another one.
fn invisible(c: char) -> bool {
    matches!(c, '\u{200B}'..='\u{200F}' | '\u{202A}'..='\u{202E}' | '\u{2060}'..='\u{2069}' | '\u{FEFF}')
}

/// The summary as shown: control and invisible formatting characters become
/// spaces, the ends are trimmed, and anything past [`MAX_SUMMARY`]
/// characters is cut with "...".
pub fn clean(summary: &str) -> String {
    let shown: String = summary
        .chars()
        .map(|c| if c.is_control() || invisible(c) { ' ' } else { c })
        .collect();
    let shown = shown.trim();
    if shown.chars().count() <= MAX_SUMMARY {
        return shown.to_string();
    }
    let cut: String = shown.chars().take(MAX_SUMMARY - 3).collect();
    format!("{}...", cut.trim_end())
}

/// The box's text: the step, how long the question stays open, and how to
/// stop everything. Yes is never the default button (`win::confirm`).
pub fn box_text(summary: &str, seconds: u64) -> String {
    format!(
        "Freefall wants to do this step:\n\n{}\n\nAllow it? No answer in {seconds} seconds means No.\n\
         Esc twice stops everything.",
        clean(summary)
    )
}

/// After a Yes, how long the window that was in front gets to come back
/// before the answer becomes No.
pub const RESTORE_WAIT: Duration = Duration::from_millis(500);
/// Closing the box normally re-activates that window by itself; after this
/// long, one `SetForegroundWindow` is tried.
pub const RESTORE_NUDGE: Duration = Duration::from_millis(100);

/// What to do next after the user's Yes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AfterYes {
    /// The window that was in front is back (or there was none): Yes stands.
    Yes,
    /// It did not come back in time: an approved step must not land
    /// somewhere else, so the answer is No.
    No,
    /// Ask Windows once to bring it back.
    Nudge,
    /// Look again shortly.
    Wait,
}

/// `saved`: the window in front before the box opened (0: none). `front`:
/// the window in front now. `since`: time since the box closed. `nudged`:
/// the one `SetForegroundWindow` was already tried.
pub fn after_yes(saved: isize, front: isize, since: Duration, nudged: bool) -> AfterYes {
    if saved == 0 || front == saved {
        AfterYes::Yes
    } else if since >= RESTORE_WAIT {
        AfterYes::No
    } else if !nudged && since >= RESTORE_NUDGE {
        AfterYes::Nudge
    } else {
        AfterYes::Wait
    }
}

/// Said when a Yes turns into No because the window could not come back.
pub const NOT_RESTORED: &str = "confirm: could not return to the window that was in front, so the answer is No";

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_yes_stands_only_once_the_window_in_front_is_back() {
        let ms = Duration::from_millis;
        assert_eq!(after_yes(0, 9, ms(0), false), AfterYes::Yes, "nothing was in front");
        assert_eq!(after_yes(5, 5, ms(0), false), AfterYes::Yes, "back at once");
        assert_eq!(
            after_yes(5, 9, ms(10), false),
            AfterYes::Wait,
            "closing the box re-activates it"
        );
        assert_eq!(after_yes(5, 9, ms(100), false), AfterYes::Nudge);
        assert_eq!(after_yes(5, 9, ms(150), true), AfterYes::Wait, "nudged once only");
        assert_eq!(after_yes(5, 5, ms(300), true), AfterYes::Yes);
        assert_eq!(after_yes(5, 9, ms(500), true), AfterYes::No);
        assert_eq!(
            after_yes(5, 0, ms(900), false),
            AfterYes::No,
            "nothing in front is not the old window"
        );
    }

    #[test]
    fn the_box_names_the_step_the_time_left_and_how_to_stop() {
        let text = box_text("type \"hello\" (field \"Name\")", 55);
        assert!(text.contains("type \"hello\" (field \"Name\")"), "{text}");
        assert!(text.contains("55 seconds means No"), "{text}");
        assert!(text.contains("Esc twice"), "{text}");
        // The words around the summary are plain ASCII.
        assert!(box_text("", 5).is_ascii());
        assert!(TITLE.is_ascii());
    }

    #[test]
    fn control_and_invisible_characters_are_shown_as_spaces() {
        assert_eq!(clean("press return\r\n\tthen\u{7}go"), "press return   then go");
        assert_eq!(clean("  type x  "), "type x");
        // A right-to-left override cannot turn the text around.
        assert_eq!(clean("click \u{202E}evil\u{202C} ok\u{200B}"), "click  evil  ok");
        assert_eq!(clean("caf\u{e9}"), "caf\u{e9}", "ordinary non-ASCII stays");
    }

    #[test]
    fn a_long_summary_is_cut() {
        let long = "x".repeat(2000);
        let shown = clean(&long);
        assert_eq!(shown.chars().count(), MAX_SUMMARY);
        assert!(shown.ends_with("..."));
        let exact = "y".repeat(MAX_SUMMARY);
        assert_eq!(clean(&exact), exact, "300 characters fit");
        // Cut on characters, never inside one.
        let wide = "\u{e9}".repeat(400);
        assert_eq!(clean(&wide).chars().count(), MAX_SUMMARY);
    }
}
