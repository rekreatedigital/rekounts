import logging
import re

log = logging.getLogger(__name__)

FILLERS = {"um", "umm", "uh", "uhh", "erm", "ah", "hmm"}

# Hedge phrases that are fillers only when punctuation marks them as asides
# (", you know,"). Every one also has a literal meaning ("I like it", "turn
# right", "I mean it"), so - unlike FILLERS - these are removed ONLY when
# delimited on both sides. Whisper reliably comma-wraps the discourse use,
# which is what makes the delimited form safe to drop.
DISCOURSE_FILLERS = {"you know", "i mean", "like", "right"}

# Words that are commonly repeated on purpose - never collapse these.
INTENTIONAL_DOUBLES = {
    "very", "no", "so", "ha", "haha", "yeah", "really", "bye", "hey",
    "hi", "ok", "okay", "please", "now", "go", "run", "help", "yes",
    "had", "long", "far", "many", "much", "super", "win", "same",
    "that", "wait", "stop", "never", "knock", "choo",
    "oui", "non", "ja", "sehr", "sí", "muy", "vamos", "hej", "ciao",
    # Languages where the doubled word IS the grammar: French "nous nous
    # sommes", Tagalog "araw araw" (every day), "iba iba" (various).
    "nous", "vous", "araw", "iba", "sige", "halo",
    "ganda", "saya", "gabi", "dahan", "oo", "hindi",
}

# Repeated digits are a phone number, a PIN or an amount, never a stutter:
# "five five five" used to be pasted as "five".
_NUMBER_WORDS = {
    "zero", "oh", "one", "two", "three", "four", "five", "six", "seven",
    "eight", "nine", "ten", "double", "triple", "hundred", "thousand",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "seventy", "eighty", "ninety",
}


def _phrase_alternation(phrases):
    """Longest-first regex alternation; spaces inside a phrase match any run
    of whitespace."""
    alts = sorted(phrases, key=len, reverse=True)
    return "|".join(r"\s+".join(map(re.escape, p.split())) for p in alts)


# An ellipsis marks a hesitation pause, not a sentence end ("uh... maybe").
_ELLIPSIS = re.compile(r"\.{2,}|…")
_NONSPACE = re.compile(r"\S")

# A filler plus the punctuation stranded around it: lead is the separator it
# hides behind ("I think, um, ..."), trail is what it drags along ("Um, ..." /
# "Uh..."). Removing only the word - the old behavior - orphans both
# (", hello there." / "I think, , we"). Require a complete whitespace-delimited
# token so quoted words, "uh-huh", "@um", "um.txt" and paths stay intact.
_FILLER_RX = re.compile(
    r"(?P<lead>[,;:]\s*)?"
    r"(?<!\S)"
    r"(?!(?<=\d\s)ah\b)"  # battery capacity, e.g. "5 Ah"
    # "um, uh" is one hesitation: taken out one by one, they strand a comma.
    r"(?P<filler>(?:" + _phrase_alternation(FILLERS) + r")"
    r"(?:[,;:.…]*\s+(?:" + _phrase_alternation(FILLERS) + r")(?![\w'-]))*)"
    r"(?P<trail>\s*[.,!?;:…]+)?"
    r"(?!\S)",
    re.IGNORECASE,
)

# Discourse fillers additionally REQUIRE delimiters: sentence start or [,;:]
# on the left, comma / period / end of text on the right. "?" and "!" on the
# right are deliberately not enough - "it works, right?" is a real question
# and stays whole.
_DISCOURSE_RX = re.compile(
    r"(?:(?P<lead>[,;:]\s+)|(?P<bos>^\s*|(?<=[.!?])\s+))"
    r"(?P<filler>" + _phrase_alternation(DISCOURSE_FILLERS) + r")"
    r"(?P<trail>\s*[,.]+|\s*$)(?!\S)",
    re.IGNORECASE,
)


# "right" next to one of these is a direction or a choice, not an aside.
_DIRECTION_WORDS = {
    "left", "up", "down", "top", "bottom", "center", "centre", "middle",
    "north", "south", "east", "west", "turn", "straight", "forward",
    "backward", "wrong", "direction", "fork",
}
_SOCIAL_ACTIONS = {"subscribe", "share", "follow", "comment"}


def _is_literal(m) -> bool:
    """Keep directions, lists of actions and labeled answers."""
    word = re.sub(r"\W", "", m.group(0)).lower()
    if word not in ("right", "like"):
        return False
    if (m.group("lead") or "").startswith(":") and m.group("trail").strip() in ("", "."):
        return True
    # Only the nearest four words matter. Bound the work per match even
    # on a long transcript of repeated navigation instructions.
    before = re.findall(r"\w+", m.string[max(0, m.start() - 96):m.start()].lower())[-4:]
    after = re.findall(r"\w+", m.string[m.end():m.end() + 96].lower())[:4]
    if word == "like":
        # Look only at adjacent list items, allowing "like, and share".
        if after[:1] == ["and"]:
            after = after[1:]
        return not _SOCIAL_ACTIONS.isdisjoint(before[-1:] + after[:1])
    return not _DIRECTION_WORDS.isdisjoint(before + after)


# These set off a clause, so one comma still belongs where they stood ("it broke,
# I mean, it failed"). The others only interrupt a phrase, commas and all.
_CLAUSE_FILLERS = {"you know", "i mean", "right"}


def _keeps_comma(m) -> bool:
    if " ".join(m.group("filler").lower().split()) in _CLAUSE_FILLERS:
        return True
    # "Yes, um, I agree": a sentence's opening word keeps its own comma.
    opening = re.search(r"(?:^|[.!?…]\s+)\S+$", m.string[max(0, m.start() - 40):m.start()])
    return opening is not None


def _drop_filler(m):
    """Decide what a removed filler leaves behind.

    ", um," takes both its commas along, except after an opening word ("Yes,
    um, I agree") and for the fillers that set off a clause; ", um." keeps the
    sentence's own period (the comma yields to it); a filler opening a sentence
    ("Um, hello") vanishes with its whole trail so the real first word takes
    sentence position; one dangling at the very end ("...that's it, um") takes
    its lead comma with it. A mid-sentence filler that carries the sentence's
    period ("did it um. Next") hands the period back instead of swallowing
    the boundary with it.
    """
    lead = m.group("lead") or ""
    trail = m.group("trail") or ""
    hard = [c for c in _ELLIPSIS.sub("", trail) if c in ".!?"]
    if lead:
        if hard:
            return hard[-1]
        if not _NONSPACE.search(m.string, m.end()):
            return ""
        if lead[0] == "," and trail.strip() == "," and not _keeps_comma(m):
            return " "
        return lead
    if hard:
        i = m.start() - 1
        while i >= 0 and m.string[i].isspace():
            i -= 1
        if i >= 0 and m.string[i] not in ".!?…":
            return hard[-1]
    return m.groupdict().get("bos") or ""


_SEP = ".,!?;:"


def _trailing_sep(token: str) -> str:
    return token[len(token.rstrip(_SEP)):]


def _is_letter(word: str) -> bool:
    return len(word) == 1 and (word.isupper() or (word.isascii() and word.isalpha()))


def _is_data_token(token: str) -> bool:
    """A digit, number word or letter, except for the common words I and a."""
    word = token.strip(_SEP)
    return (any(c.isdigit() for c in word)
            or word.lower() in _NUMBER_WORDS
            or (_is_letter(word) and word not in ("I", "i", "a")))


def _repeat_length(out, tokens, i):
    """Length (3, 2 or 1) of the phrase ending at out[-1] that repeats,
    normalized, at tokens[i:] - or 0 when nothing repeats there."""
    def norm(t):
        return t.lower().strip(_SEP)

    for n in (3, 2, 1):
        if len(out) < n or i + n > len(tokens):
            continue
        prev, nxt = out[-n:], tokens[i:i + n]
        pn = [norm(t) for t in prev]
        if pn != [norm(t) for t in nxt]:
            continue
        if not all(pn):
            continue                    # punctuation-only tokens
        if all(_is_data_token(t) for t in prev + nxt):
            continue                    # "one two three one two three"
        # A different adjacent letter distinguishes "H A W A I I" from
        # "I I want". Include the entire phrase for "M I S S I S S".
        if all(_is_letter(w) for w in pn):
            neighbors = [t.strip(_SEP) for t in out[-n - 1:-n] + tokens[i + n:i + n + 1]]
            if len(set(pn)) > 1 or any(_is_letter(w) and _is_data_token(w) for w in neighbors):
                continue
        # A sentence end in the first copy is a real boundary ("It. It"); one
        # inside the second copy (before its last token) means the "repeat"
        # spans two sentences - both stay.
        if any(t[-1] in ".!?" for t in prev):
            continue
        if any(t[-1] in ".!?" for t in nxt[:-1]):
            continue
        # Emphatic repeats ("no no", "very very very") are deliberate.
        if all(w in INTENTIONAL_DOUBLES for w in pn):
            continue
        return n
    return 0


# --------------------------------------------------------- spacing & capitals
# A comma can be stranded against the next word ("hello ,world").
# Preserve prefixes such as :hover and !enabled.
_STRANDED_PUNCTUATION = re.compile(
    r"(?<!\s)\s+(,(?=[^\W\d_])|[,!?;:](?=\s|$|[\"'\u201d\u2019)]))")
# Whitespace before a lone period. ".5" and "..." start with one on purpose,
# and so do the names below, so those are decided in _attach_period.
_STRANDED_PERIOD = re.compile(r"(?<!\s)\s+\.(?![.\d/\\])(\w*)")
_DOT_NAMES = frozenset("""
    env gitignore gitattributes dockerignore npmrc nvmrc bashrc zshrc profile
    htaccess editorconfig prettierrc eslintrc babelrc vscode github cursor claude
    gitconfig vimrc zprofile eslintignore prettierignore idea pem heic flac split
    ssh aws config cache venv git net com org ph io ai app dev co edu gov
    json yaml yml toml ini cfg conf xml csv tsv txt md rst log pdf doc docx xls
    xlsx ppt pptx html htm css scss js jsx ts tsx mjs cjs py ipynb rb go rs java
    kt swift c h cpp cs php sh bat ps1 sql db sqlite png jpg jpeg gif svg webp
    ico mp3 mp4 wav mov m4a zip tar gz rar exe msi dmg pkg apk iso dll lock
""".split())


def _attach_period(m):
    word = m.group(1)
    if not word:
        return "."                          # "done ." -> "done."
    if (word.lower() in _DOT_NAMES or "_" in word
            or m.string.startswith(("(", "-", "/", "\\"), m.end())):
        return m.group(0)                   # "the .env file" is spelled that way
    return ". " + word                      # "it works .yes" -> "it works. yes"


# Two words with sentence punctuation between them and no space. Periods and
# colons are absent on purpose: they are the ones that live inside tokens.
_GLUED_WORDS = re.compile(r"(?<=[^\W\d_])([,;!?])(?=[^\W\d_])")
# Inside these even a comma or "?" is part of the address.
_ADDRESS_LIKE = re.compile(r"^www\.|[:@/\\=]|\w\.\w")
# A first "word" that is really a file, address or identifier: capitalizing it
# would change what it refers to.
_IS_NAME_NOT_WORD = re.compile(r"\w[._@\\]\w|://|:\d|\w\(|^v\d")
# Text ending like this has not finished a sentence: an ellipsis, dotted
# initials (a.m., e.g., U.S., Ph.D.) or an everyday abbreviation. The model's own
# capital or lowercase letter is then the better evidence, so it is kept. "no."
# is absent on purpose: it ends far more sentences than it abbreviates "number".
_NOT_A_SENTENCE_END = re.compile(
    r"(?:\.\.|\u2026|\b(?:[A-Za-z]{1,2}\.){2,}"
    r"|\b(?-i:[A-Z]{1,2}\.\s[A-Z]{1,2}\.)|\d\s+in\."
    r"|\b(?:etc|vs|approx|dept|incl|inc|ltd|jr|sr|mr|mrs|ms|dr|st"
    r"|p|fig|ch|sq|ft|cm|mi|sra|srta"
    r"|(?-i:Mon|Tues?|Wed|Thu|Thurs?|Fri|Sat|Sun"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)"
    r"|prof|engr|atty|gov|vol|ext|tel)\.)$", re.IGNORECASE)


# Prefix for the per-rule group names build_replacements emits. Must be a valid
# Python identifier start, and must not collide with anything a user could put
# in the dictionary — group names come from this counter, never from their text.
_GROUP = "rk"


def build_replacements(pairs):
    """Compile (sounds_like, correct_word) pairs into one alternation regex.

    Returns ``(pattern, lookup)`` where lookup is keyed by GROUP NAME, so the
    caller reads the answer off the match object rather than turning the matched
    text back into a dictionary key.

    That indirection is the point. Keying by ``matched.lower()`` looked
    equivalent and was not: ``re.IGNORECASE`` uses Unicode simple case folding,
    whose equivalence classes are wider than ``str.lower()``. Three BMP
    characters — U+017F LONG S, U+0130 CAPITAL I WITH DOT ABOVE, U+0131 DOTLESS
    I — match a plain s/i under IGNORECASE but do not lower() to one, so a rule
    for "sam altman" could match "ſam altman" and then miss its own key. The
    KeyError that followed carried the matched span, which is a fragment of the
    user's dictation, into a log file that promises never to hold one. Naming
    the alternatives removes the lookup, and with it the whole failure mode.

    One combined pattern means a single left-to-right pass, so a replacement can
    never be re-matched by a later rule (a -> b, b -> c must not yield c).
    Longest phrase first so "cooper netties" wins over a "netties" rule.
    Word boundaries use lookarounds rather than \\b so multi-word phrases whose
    edges aren't word characters still anchor correctly.
    """
    # Deduplicated first, keyed the way the old lookup was: a dictionary holding
    # the same misheard form twice keeps the later correction, and only one
    # alternative is emitted for it.
    cleaned = {}
    for heard, correct in pairs or ():
        if not isinstance(heard, str) or not isinstance(correct, str):
            continue
        heard = " ".join(heard.split())
        correct = correct.strip()
        if heard and correct:
            cleaned[heard.lower()] = (heard, correct)
    if not cleaned:
        return None, {}
    entries = sorted(cleaned.values(), key=lambda p: len(p[0]), reverse=True)
    # Whitespace inside a phrase matches any run of whitespace, so "sounds like"
    # still matches a transcript that came out as "sounds  like".
    # Mark only the winning rule. Opening a capture before every failed
    # alternative makes the regex engine repeatedly clear earlier group slots.
    alts = [r"\s+".join(re.escape(w) for w in heard.split()) + rf"(?!\w)(?P<{_GROUP}{i}>)"
            for i, (heard, _) in enumerate(entries)]
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(alts) + ")", re.IGNORECASE)
    lookup = {f"{_GROUP}{i}": correct for i, (_, correct) in enumerate(entries)}
    return pattern, lookup


# A word that starts lowercase but carries a capital of its own: "iPhone",
# "eBay", "npmRun". That spelling is deliberate, so sentence-start
# capitalization must leave it alone rather than produce "IPhone".
_OWN_CAPITAL = re.compile(r"^[a-z]\w*[A-Z]")


def _cap_word(word: str) -> str:
    if _OWN_CAPITAL.match(word):
        return word
    return word[:1].upper() + word[1:]


def _apply_case(matched: str, correct: str) -> str:
    """Keep a sentence-initial capital when the stored word is plain lowercase.

    If the user typed any capital themselves ("iPhone", "Rekounts") that IS
    the spelling they asked for, so it's used verbatim - force-capitalizing it
    would produce "IPhone".
    """
    if correct.islower() and matched[:1].isupper():
        return correct[:1].upper() + correct[1:]
    return correct


# The models can write any byte. In a chat box a line break sends the message, in
# a terminal it runs what was said so far.
_INVISIBLE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


class TextCleaner:
    def __init__(self, strip_fillers=True, auto_capitalize=True, fix_punctuation_spacing=True,
                 collapse_repeats=False, strip_discourse_fillers=False,
                 replacements_provider=None):
        self.strip_fillers = strip_fillers
        self.auto_capitalize = auto_capitalize
        self.fix_punctuation_spacing = fix_punctuation_spacing
        self.collapse_repeats = collapse_repeats
        self.strip_discourse_fillers = strip_discourse_fillers
        # Callable -> list[tuple[sounds_like, correct_word]] from the dictionary.
        # Read fresh on every clean() so a word added in the dashboard applies to
        # the very next dictation. Default None = no replacements at all.
        self.replacements_provider = replacements_provider

    def clean(self, text: str) -> str:
        text = _INVISIBLE.sub(" ", text or "").strip()
        if not text:
            return ""
        # First, before anything else touches the words: a misheard form may
        # itself contain a filler ("uh mazon") or a stutter, and stripping those
        # first would leave nothing for the rule to match.
        text = self._apply_replacements(text)
        if self.strip_fillers:
            text = self._strip_fillers(text)
        # Collapse before the discourse pass: "you know, you know, fine"
        # first loses the stutter, then the surviving ", you know," marker.
        if self.collapse_repeats:
            text = self._collapse_repeats(text)
        if self.strip_discourse_fillers:
            text = self._strip_discourse(text)
        if self.fix_punctuation_spacing:
            text = self._fix_spacing(text)
        if self.auto_capitalize:
            text = self._capitalize(text)
        return text.strip()

    def _apply_replacements(self, text: str) -> str:
        """Swap each dictionary word's misheard form for its correct spelling.
        Never raises: a broken provider must not cost the user their dictation.

        Split into two guarded steps because they can say different amounts. The
        first has not seen the transcript — a provider that cannot read the
        dictionary, or a pattern that will not compile, is a real problem worth
        naming in full. The second is standing on the user's words, so it
        reports the exception TYPE and nothing else: an exception's message is
        written by whatever raised it and can quote the text it choked on, which
        is exactly how a KeyError used to put a phrase from a dictation into a
        log file that promises never to hold one. build_replacements no longer
        has a lookup that can miss, so this is the belt to that fix's braces —
        it closes the whole class rather than the one instance.
        """
        provider = self.replacements_provider
        if provider is None:
            return text
        try:
            pattern, lookup = build_replacements(provider())
        except Exception as e:
            log.warning("dictionary replacements unavailable (ignored): %s", e)
            return text
        if pattern is None:
            return text
        try:
            return pattern.sub(
                lambda m: _apply_case(m.group(0), lookup[m.lastgroup]), text)
        except Exception as e:
            log.warning("dictionary replacements failed (ignored): %s",
                        type(e).__name__)
            return text

    def _collapse_repeats(self, text: str) -> str:
        """Collapse an immediately-repeated word or short phrase (1-3 words,
        case-insensitive): the restart stutter "I'm gonna I'm gonna do it"
        and Whisper's segment-seam duplicates ("...and at the At the same
        time..."). Intentional doubles ("very very") and repeats across a
        sentence boundary survive."""
        tokens = text.split()
        out = []
        i = 0
        while i < len(tokens):
            n = _repeat_length(out, tokens, i)
            if n:
                # Keep the FIRST copy (it owns the sentence-start capital) but
                # give it the dropped copy's trailing separator - that is the
                # one that connects to what follows: "gonna, gonna do" ->
                # "gonna do", "gonna gonna, do" -> "gonna, do".
                out[-1] = out[-1].rstrip(",;:") + _trailing_sep(tokens[i + n - 1])
                i += n
            else:
                out.append(tokens[i])
                i += 1
        return " ".join(out)

    def _strip_fillers(self, text: str) -> str:
        out = _FILLER_RX.sub(_drop_filler, text)
        return re.sub(r"\s{2,}", " ", out).strip()

    def _strip_discourse(self, text: str) -> str:
        out = _DISCOURSE_RX.sub(
            lambda m: m.group(0) if _is_literal(m) else _drop_filler(m), text)
        out = re.sub(r"\s{2,}", " ", out).strip()
        # A hedge that IS the whole utterance ("Right.") is a real answer,
        # not an aside - deleting it would insert nothing with no feedback.
        if not out:
            return text
        return out

    def _fix_spacing(self, text: str) -> str:
        """Tidy the space around punctuation without ever editing a token.

        The speech model already spaces its sentences correctly (367 real
        dictations: not one missing space). What this must not do is "repair"
        the punctuation INSIDE something - 6.3, 3:30, 1,500, rekounts.com,
        a.m., "..." - which is what it used to do to every one of them.
        So a period or colon between two characters is always left alone, and
        only punctuation that cannot be part of a token gets a space.
        """
        text = _STRANDED_PUNCTUATION.sub(r"\1", text)
        text = _STRANDED_PERIOD.sub(_attach_period, text)
        text = re.sub(r"\S+", lambda m: m.group(0) if _ADDRESS_LIKE.search(m.group(0))
                      else _GLUED_WORDS.sub(r"\1 ", m.group(0)), text)
        return re.sub(r"\s{2,}", " ", text).strip()

    def _capitalize(self, text: str) -> str:
        """Capitalize the first word, and any word that follows a sentence end."""
        def cap(m):
            word = m.group(2)
            if _IS_NAME_NOT_WORD.search(word):
                return m.group(0)           # config.json, rekounts.com
            return m.group(1) + _cap_word(word)

        def cap_after_sentence(m):
            # Every exception fits in the last few characters (for longer
            # initials the final two components suffice). Never rescan the
            # entire transcript for each potential sentence.
            return m.group(0) if _NOT_A_SENTENCE_END.search(
                m.string, max(0, m.start() - 16), m.start() + 1) else cap(m)

        text = re.sub(r"^(\s*)([a-z]\S*)", cap, text)
        # Not across a closing quote: '"Coming?" she asked.' is one sentence.
        # Leave the last stop for the next match ("yes. good.").
        return re.sub(r"([.!?]\s+)([a-z]\S*?)(?=[.!?]?(?:\s|$))", cap_after_sentence, text)
