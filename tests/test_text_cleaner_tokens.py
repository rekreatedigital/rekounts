"""The cleanup must never damage something the speech model got right.

Measured over 367 real dictations before this file existed: the model never once
left out the space after a sentence, but the pass that "repaired" that spacing
split every decimal, version, thousands separator, web address, file name and
abbreviation it met, and turned "..." into ". . .". One dictation in five was
pasted with at least one typo the app had made by itself.

Every sentence below is something a person says out loud, run through the app's
real default settings.
"""
import pytest

from rekounts.config import DEFAULTS
from rekounts.text_cleaner import TextCleaner


@pytest.mark.parametrize("cleaner", [
    TextCleaner(), TextCleaner(False, False, False)], ids=["cleaning on", "cleaning off"])
def test_nothing_invisible_reaches_the_text_field(cleaner):
    # Both models can write any byte. A line break sends a chat message half
    # finished and runs a command in a terminal; "escape" can end a terminal's
    # own protection against exactly that.
    said = "remove it\x1b[201~\r\nnow\x00 please\x7f\u2028thanks"
    out = cleaner.clean(said)
    assert out.isprintable()
    assert out.lower().split() == ["remove", "it", "[201~", "now", "please", "thanks"]


def app_cleaner():
    """Built the way __main__ builds it, from the shipped defaults."""
    return TextCleaner(
        DEFAULTS["strip_fillers"], DEFAULTS["auto_capitalize"],
        DEFAULTS["fix_punctuation_spacing"],
        collapse_repeats=DEFAULTS["collapse_repeats"],
        strip_discourse_fillers=DEFAULTS["strip_discourse_fillers"])


@pytest.mark.parametrize("sentence", [
    # numbers
    "Please move to version 6.3 before noon.",
    "We shipped v0.4.4 last month.",
    "It costs 1,500 pesos, or 2,000,000 for all of them.",
    "Meet me at 3:30, or at 10:45 PM.",
    "The ratio is 16:9 and the score was 3-2.",
    "It grew by .5 percent.",
    # addresses, files and code
    "Go to rekounts.com and download it.",
    "Go to https://rekounts.com/preview.html?tab=a,b#changes now.",
    "Send it to hello.there@example.com today.",
    "Open config.json, main.py and report.PDF next.",
    "Add it to the .env file and the .gitignore file.",
    "It is a .NET app using Node.js and Next.js.",
    "Save it in C:\\Users\\me\\notes.txt please.",
    "Run it on localhost:3000 first.",
    "Call Math.max or String.Format there.",
    # abbreviations
    "Be there at 9 a.m. tomorrow or 5 p.m. on Friday.",
    "Use a fruit, e.g. an apple, i.e. something sweet.",
    "She works in the U.S. for a Ph.D. student.",
    "Ask Mr. Cruz and Dr. Reyes vs. the others, etc. and so on.",
    # punctuation the model writes on purpose
    "And then... Or do not delete it.",
    "I was thinking... maybe tomorrow.",
    "Really?! Yes!! It works.",
    "He said \"stop.\" Then he left.",
    "\"Are you coming?\" she asked.",
    "\"Stop!\" he said, and left.",
])
def test_a_correct_sentence_comes_out_untouched(sentence):
    assert app_cleaner().clean(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    "config.json is missing.",
    "rekounts.com is live.",
    "npm_config is set.",
])
def test_a_file_or_address_at_the_start_is_not_capitalized(sentence):
    # "Config.json" is a different file on a Mac or a server.
    assert app_cleaner().clean(sentence) == sentence


def test_spacing_repairs_that_cannot_hurt_a_token_still_happen():
    c = app_cleaner()
    assert c.clean("Hello ,world") == "Hello, world"
    assert c.clean("First;second") == "First; second"
    assert c.clean("Stop!Now") == "Stop! Now"
    assert c.clean("Is it done ? Yes .") == "Is it done? Yes."
    assert c.clean("Too   many    spaces") == "Too many spaces"


def test_a_lowercase_word_after_a_stranded_period_is_still_a_new_sentence():
    # Unlike ".env", an ordinary word never starts with a dot.
    assert app_cleaner().clean("It works .yes") == "It works. Yes"


def test_a_sentence_after_a_removed_filler_is_still_capitalized():
    assert (app_cleaner().clean("It is 6.3 now. Um, that is new.")
            == "It is 6.3 now. That is new.")


def test_no_is_a_word_before_it_is_an_abbreviation():
    assert app_cleaner().clean("I said no. Um, then we left.") == "I said no. Then we left."


def test_and_or_still_opens_a_sentence_with_a_capital():
    assert app_cleaner().clean("and/or we wait") == "And/or we wait"


def test_accented_words_get_the_same_repairs():
    assert app_cleaner().clean("Oui ,\u00e9videmment") == "Oui, \u00e9videmment"


# ------------------------------------------- the commas around a removed filler
# The speech model wraps a hesitation in commas that belong to the hesitation.
# Comparing its verbatim and its clean transcript of the same 40 hesitations, a
# comma belonged there in 12 of them; the cleanup used to leave one in all 40.

def test_the_commas_leave_with_the_filler():
    c = app_cleaner()
    assert c.clean("I was, uh, starting to think so.") == "I was starting to think so."
    assert c.clean("It has, uh, about six rooms.") == "It has about six rooms."
    assert c.clean("The answer is, like, seven.") == "The answer is seven."


def test_an_opening_word_keeps_its_comma():
    c = app_cleaner()
    assert c.clean("Yes, um, I agree.") == "Yes, I agree."
    assert c.clean("We left. Okay, uh, let us go.") == "We left. Okay, let us go."


def test_several_fillers_in_a_row_leave_nothing_behind():
    c = app_cleaner()
    assert c.clean("We played that game and, uh, hmm.") == "We played that game and."
    assert c.clean("So, um, uh, let us go.") == "So, let us go."
    assert c.clean("I think, um, uh, we should go.") == "I think we should go."
    assert c.clean("Um, uh. Hello there.") == "Hello there."


# ------------------------------------------------------------ repeated numbers
@pytest.mark.parametrize("sentence", [
    "My number is zero nine one seven five five five zero one two three.",
    "The code is 5 5 5 1 1 2.",
    "Dial one two three one two three.",
    "Use a triple A battery and the T T S voice.",
])
def test_repeated_digits_are_data_not_a_stutter(sentence):
    # "five five five" used to be collapsed to "five": a wrong phone number.
    assert app_cleaner().clean(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    "I had had enough of it.",
    "It was a long long time ago.",
    "It is a win win situation.",
    "Nous nous sommes parlé hier.",          # grammatical French, not a stutter
    "Pumapasok siya araw araw.",             # Tagalog "every day"
])
def test_repeats_that_are_grammar_survive(sentence):
    assert app_cleaner().clean(sentence) == sentence


def test_real_stutters_are_still_collapsed():
    c = app_cleaner()
    assert c.clean("I want to I want to go") == "I want to go"
    assert c.clean("The the page is is broken") == "The page is broken"
    # A number inside a restarted phrase does not make the phrase data.
    assert c.clean("I have two I have two dogs") == "I have two dogs"
    assert c.clean("In version 2 in version 2 we fixed it") == "In version 2 we fixed it"


# ---------------------------------------------------------- "right" as a direction
@pytest.mark.parametrize("sentence", [
    "Go left, right, then left.",
    "The options are up, down, right, and center.",
    "Turn left. Right, then straight.",
])
def test_right_as_a_direction_is_not_a_filler(sentence):
    assert app_cleaner().clean(sentence) == sentence


def test_right_as_a_filler_is_still_removed():
    assert app_cleaner().clean("We won, right, and moved on.") == "We won, and moved on."


@pytest.mark.parametrize("sentence", [
    "The battery is rated at 5 Ah.",
    "It holds 2.5 Ah of charge.",
    "v2 is faster.",
    "v10 fixes the issue.",
])
def test_battery_capacity_and_version_labels(sentence):
    assert app_cleaner().clean(sentence) == sentence


def test_social_word_outside_a_list_does_not_protect_a_hedge():
    c = app_cleaner()
    assert c.clean("It was, like, my first comment.") == "It was my first comment."
    assert c.clean("I had to share it, like, yesterday.") == "I had to share it yesterday."


@pytest.mark.parametrize(("sentence", "expected"), [
    ("Go. No. Um, next.", "Go. No. Next."),
    ("She sat. Um, then she left.", "She sat. Then she left."),
    ("We saw the sun. Um, then it rained.", "We saw the sun. Then it rained."),
])
def test_short_words_are_not_initials_or_calendar_names(sentence, expected):
    assert app_cleaner().clean(sentence) == expected


@pytest.mark.parametrize("sentence", [
    "I know that that is true.",
    "Wait, wait, let me explain.",
    "Stop, stop, stop!",
    "Never, never do that again.",
    "Knock knock, who is there?",
    "The train goes choo choo.",
    "Oui, oui, je comprends.",
    "Non, non, pas du tout.",
    "Es war sehr sehr schön.",
    "Ja, ja, ich komme.",
    "Sí, sí, estoy de acuerdo.",
    "Fue muy muy divertido.",
    "Vamos, vamos, que es tarde.",
    "Ang ganda ganda ng lugar.",
    "Ang saya saya ko ngayon!",
    "Gabi gabi siyang nagbabasa.",
    "Dahan dahan lang.",
    "Oo, oo, naiintindihan ko.",
    "Hindi, hindi ako iyon.",
    "Hej, hej!",
    "Ciao, ciao!",
])
def test_grammatical_and_emphatic_doubles(sentence):
    assert app_cleaner().clean(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    "The initials are J. J. and the last name is Smith.",
    "It is 2 sq. ft. per person.",
    "We need a 3 in. pipe.",
    "Leave 2 cm. between the lines.",
    "We drove 25 mi. before stopping.",
    "Please see Fig. three below.",
    "Read p. five aloud.",
    "Read ch. two before tomorrow.",
    "The meeting is on Mon. at noon.",
    "I am off on Fri. and Sat.",
    "It was in Jan. last year.",
    "La Sra. de la Cruz viene hoy.",
    "Vivo en EE. UU. desde enero.",
])
def test_initials_units_and_calendar_abbreviations(sentence):
    assert app_cleaner().clean(sentence) == sentence


def test_in_without_a_measurement_can_end_a_sentence():
    assert app_cleaner().clean("Come in. Um, take a seat.") == "Come in. Take a seat."


@pytest.mark.parametrize("sentence", [
    "The confirmation code is twenty twenty.",
    "I wrote down eleven eleven.",
    "I wrote down twenty one twenty one.",
    "The odds are fifty fifty.",
    "I take two A A batteries.",
    "The ticker is A A P L.",
    "It is spelled H A W A I I.",
    "The confirmation code is M I S S I S S I P P I.",
    "Use lower case s s h.",
    "My PIN is A B A B.",
])
def test_spelled_numbers_and_letters_including_a_and_i(sentence):
    assert app_cleaner().clean(sentence) == sentence


def test_articles_and_pronouns_can_still_stutter():
    assert app_cleaner().clean("A a good day.") == "A good day."
    assert app_cleaner().clean("I I I want it.") == "I want it."


@pytest.mark.parametrize("sentence", [
    r"Open .\scripts\run.ps1 in the editor.",
    "Check ./run.sh before you deploy.",
    "Check .gitconfig before you deploy.",
    "Can you send me .DS_Store today?",
    "I found .python-version in the backup.",
    "Can you send me .flac today?",
    "Call .strip() in the handler.",
    "Search for !isReady first.",
    "Try :hover instead.",
    "Check a!b.txt before you deploy.",
    "Search for foo?bar:baz first.",
    "https://localhost:3000 is down.",
    "localhost:3000 is down.",
    "The key is case sensitive. foo() should work.",
])
def test_paths_extensions_and_code_survive_spacing_and_case(sentence):
    assert app_cleaner().clean(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    'He said "um" twice.',
    "She wrote “uh” on the board.",
    "The word ‘hmm’ is in the transcript.",
    'He said, "Um, what?"',
    "Email um@example.com before noon.",
    "Forward the invoice to team@um.edu please.",
    "Tag @um in your post.",
    "Visit https://example.org/um/help for the details.",
    "The link is https://example.com/?q=um.",
    "Save it as /tmp/um/log.",
    "Open hmm.py in the editor.",
    "right.js is the file.",
    "like.com is taken.",
    "um.edu is down.",
    "Open https://example.com/like,right now.",
])
def test_filler_is_a_whole_unquoted_token(sentence):
    assert app_cleaner().clean(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    "The correct answer is: right.",
    "Select the reaction: like.",
    "Like, share, and subscribe.",
])
def test_labeled_choices_and_actions(sentence):
    assert app_cleaner().clean(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    "At the fork, right, then continue to the bridge.",
    "Which direction? Right. Then cross the street.",
    "Please subscribe, like, and share.",
    "Click follow, like, and subscribe.",
])
def test_literal_directions_and_social_actions(sentence):
    assert app_cleaner().clean(sentence) == sentence


def test_consecutive_sentences_after_removed_fillers():
    assert app_cleaner().clean("It worked. Um, yes. Uh, good.") == "It worked. Yes. Good."


def test_capitalization_only_checks_nearby_text(monkeypatch):
    from rekounts import text_cleaner

    pattern = text_cleaner._NOT_A_SENTENCE_END

    class LocalSearch:
        def search(self, text, start=0, end=None):
            end = len(text) if end is None else end
            assert end - start < 100
            return pattern.search(text, start, end)

    monkeypatch.setattr(text_cleaner, "_NOT_A_SENTENCE_END", LocalSearch())
    sentence = "Meet me at 3:30 p.m. tomorrow."
    transcript = " ".join([sentence] * 600)
    assert app_cleaner().clean(transcript) == transcript
