"""Tests for the REAL Windows input-synthesis path.

Until now ``test_text_inserter.py`` covered only policy, through a fake
backend — the actual ctypes/SendInput code that corrupted people's dictations
had no coverage at all. These tests drive the genuine :class:`_Win32Backend`
(real structs, real event construction) and intercept only the final
``_send`` call, so everything up to the syscall is exercised without moving
the user's keyboard.

What they pin down, and why each one matters:

  * one SendInput array per chunk, not one per character — the shipped bug was
    ~2700 separate injections spread over seconds,
  * a UTF-16 surrogate pair is never torn across two arrays — the shipped code
    sent the two halves as two independent calls, so a mid-burst interruption
    could deliver a lone surrogate,
  * chunk boundaries never split a character,
  * the between-chunk predicate is honoured, so a focus change stops delivery
    instead of spraying the tail into another app,
  * newlines are real Return keypresses and ``\\r`` is dropped.

See ``tools/injection_harness.py`` for the end-to-end reproduction these
guarantees were derived from.
"""

import sys
import types

import pytest

from rekounts.text_inserter import (
    CF_UNICODETEXT,
    InsertResult,
    TextInserter,
    VK_RETURN,
    _KEYSTROKE_SAFE_CHARS,
    _WIN_ATOMIC_CHUNK_CHARS,
)

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="exercises the Win32 ctypes input path")
if sys.platform == "win32":
    import win32clipboard


@pytest.fixture
def backend():
    """A real _Win32Backend whose SendInput is intercepted, not suppressed.

    Every struct, flag and code path below the interception point is the real
    one; only the syscall itself is replaced, so these tests cannot type into
    the developer's desktop.
    """
    from rekounts.text_inserter import _Win32Backend

    be = _Win32Backend()
    be.sent = []
    be._send = lambda events: be.sent.append(list(events))
    return be


class _Clipboard:
    """win32clipboard with a private memory: the developer's own is left alone."""

    def __init__(self, held=None):
        self.data, self.names = dict(held or {}), {}
        self.changes = self.changes_at_opening = 0
        self.busy = 0           # how many more tries another program holds it for
        self.copied_meanwhile = None

    def OpenClipboard(self):
        if self.busy:
            self.busy -= 1
            if self.copied_meanwhile and not self.busy:
                self.data, self.changes = self.copied_meanwhile, self.changes + 1
            raise OSError("access denied")
        self.changes_at_opening = self.changes

    def CloseClipboard(self):
        # Measured on Windows Server 2025 and 2022: the number goes up by 1 when it is
        # emptied, by 1 for each kind of data, and by 3 more when it is closed after
        # that. One read any earlier is not the one we find later.
        if self.changes != self.changes_at_opening:
            self.changes += 3

    def EmptyClipboard(self):
        self.data = {}
        self.changes += 1

    def SetClipboardData(self, fmt, handle):
        # The real one also takes text and bytes, but first tries to read a number
        # in them and uses that as an address: "7" kills the whole process.
        assert isinstance(handle, int), "only a memory handle is safe here"
        self.data[fmt] = win32clipboard.GetGlobalMemory(handle)
        self.changes += 1

    def GetClipboardDataHandle(self, fmt):
        return fmt

    def GetGlobalMemory(self, handle):
        return self.data[handle]

    def EnumClipboardFormats(self, after):
        later = sorted(f for f in self.data if f > after)
        return later[0] if later else 0

    def RegisterClipboardFormat(self, name):
        return self.names.setdefault(name, 0xC000 + len(self.names))


def _as_windows_keeps_it(text):
    return (text + "\0").encode("utf-16-le")


@pytest.mark.parametrize("text", ["7", "42", "09171234567", " 1_000 ", "hello 😀"])
def test_a_number_is_pasted_and_given_back_like_any_other_text(backend, text):
    # Copy a phone number, dictate something: the app was gone. A code or an
    # amount: the app survived, what the user had copied did not.
    kept = _as_windows_keeps_it(text)
    backend._clip = clip = _Clipboard({CF_UNICODETEXT: kept, 1: text.encode() + b"\0"})
    before = backend.backup_clipboard()
    backend.set_clipboard_text(text)
    assert clip.data[CF_UNICODETEXT] == kept
    backend.restore_clipboard(before)
    assert clip.data[CF_UNICODETEXT] == kept
    assert clip.data[1] == text.encode() + b"\0"


def test_copied_files_are_given_back(backend):
    # A list of files (CF_HDROP) is a header plus names, not a text.
    files = b"\x14\0\0\0" + b"\0" * 12 + b"\1\0\0\0" + _as_windows_keeps_it("C:\\a.txt\0")
    backend._clip = clip = _Clipboard({15: files})
    before = backend.backup_clipboard()
    backend.set_clipboard_text("a dictation")
    backend.restore_clipboard(before)
    assert clip.data[15] == files


@pytest.fixture
def shared(backend, monkeypatch):
    """A backend whose clipboard another program may be holding."""
    monkeypatch.setattr("rekounts.text_inserter.time.sleep", lambda seconds: None)
    backend._clip = clip = _Clipboard({CF_UNICODETEXT: _as_windows_keeps_it("copied before")})
    backend.clipboard_sequence = lambda: clip.changes
    backend.foreground_window = lambda: 4242
    backend.is_no_target = backend.is_blocked = lambda hwnd: False
    backend.modifiers_down = lambda: False
    return backend


@pytest.mark.parametrize("busy_while", ["saving", "borrowing", "giving back"])
def test_a_busy_clipboard_does_not_cost_what_was_copied(shared, busy_while):
    """Another program held it for more than 60 ms: what the user had copied was
    gone, and the dictation in its place."""
    clip, before = shared._clip, None
    for step, do in (("saving", shared.backup_clipboard),
                     ("borrowing", lambda: shared.set_clipboard_text("a dictation")),
                     ("giving back", lambda: shared.restore_clipboard(before))):
        clip.busy = 25 if step == busy_while else 0
        before = do() or before
    assert clip.data[CF_UNICODETEXT] == _as_windows_keeps_it("copied before")


def test_without_a_backup_the_words_are_typed(shared, monkeypatch):
    """The clipboard stays locked: it is left alone, and the words still arrive."""
    monkeypatch.setattr(shared, "_open_clipboard", lambda: False)
    ins = TextInserter(restore_delay=0, backend=shared)
    assert ins.insert("a dictation") == InsertResult.TYPED
    assert text_of(shared.sent) == "a dictation"
    assert shared._clip.data[CF_UNICODETEXT] == _as_windows_keeps_it("copied before")


def test_what_is_copied_while_we_wait_stays(shared):
    before = shared.backup_clipboard()
    shared.set_clipboard_text("a dictation")
    new = {CF_UNICODETEXT: _as_windows_keeps_it("copied just now")}
    shared._clip.busy, shared._clip.copied_meanwhile = 25, new
    shared.restore_clipboard(before)
    assert shared._clip.data == new


@pytest.mark.parametrize("swapped, button", [(False, 0x02), (True, 0x01)])
def test_the_right_mouse_button_is_the_one_that_opens_the_menu(backend, swapped, button):
    # GetAsyncKeyState means the button on the right hand side, not what it does.
    held = set()
    backend._user32 = types.SimpleNamespace(
        GetSystemMetrics=lambda which: int(swapped and which == 23),
        GetAsyncKeyState=lambda key: -0x8000 if key in held else 0)
    assert backend.right_button_down() is False
    held.add(button)
    assert backend.right_button_down() is True


def test_a_clipboard_that_never_gets_free_does_not_hang_the_app(backend):
    backend._clip = clip = _Clipboard()
    clip.busy = float("inf")
    assert backend._open_clipboard(patience=0.03) is False


# Windows leaves anything marked with this out of the clipboard history (Win+V)
# and does not send it to the user's other devices.
_PRIVATE = "ExcludeClipboardContentFromMonitorProcessing"


def test_a_dictation_stays_out_of_the_clipboard_history(backend):
    backend._clip = clip = _Clipboard()
    backend.set_clipboard_text("a private dictation")
    assert clip.data[CF_UNICODETEXT] == _as_windows_keeps_it("a private dictation")
    assert clip.names.get(_PRIVATE) in clip.data


def test_giving_the_clipboard_back_does_not_copy_it_into_the_history_again(backend):
    backend._clip = clip = _Clipboard({CF_UNICODETEXT: b"what the user copied"})
    before = backend.backup_clipboard()
    backend.set_clipboard_text("a private dictation")
    backend.restore_clipboard(before)
    assert clip.data[CF_UNICODETEXT] == b"what the user copied"
    assert clip.names.get(_PRIVATE) in clip.data


def test_an_empty_clipboard_is_given_back_empty(backend):
    backend._clip = clip = _Clipboard()
    before = backend.backup_clipboard()
    backend.set_clipboard_text("a private dictation")
    backend.restore_clipboard(before)
    assert clip.data == {}


def test_a_missing_privacy_mark_never_costs_the_paste(backend):
    backend._clip = clip = _Clipboard()

    def refuse(name):
        raise OSError("no more formats")

    clip.RegisterClipboardFormat = refuse
    backend.set_clipboard_text("still arrives")
    assert clip.data == {CF_UNICODETEXT: _as_windows_keeps_it("still arrives")}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


def scans(array):
    """The wScan values of the UNICODE key-DOWN events in one SendInput array."""
    return [e.ki.wScan for e in array
            if e.ki.dwFlags == KEYEVENTF_UNICODE]


def text_of(sent):
    """Reassemble the UTF-16 the backend actually put on the wire."""
    units = []
    for array in sent:
        units.extend(scans(array))
    return "".join(chr(u) for u in units).encode(
        "utf-16-le", "surrogatepass").decode("utf-16-le")


# ---------------------------------------------------------------------------
# Atomicity
# ---------------------------------------------------------------------------
def test_short_text_is_one_single_sendinput_call(backend):
    backend.type_unicode("hello")
    assert len(backend.sent) == 1


def test_one_call_carries_down_and_up_for_every_character(backend):
    backend.type_unicode("abc")
    assert len(backend.sent[0]) == 6      # 3 chars x (down + up)


def test_long_text_uses_far_fewer_calls_than_characters(backend):
    # The regression under test: the shipped code made one call per character.
    text = "x" * 600
    backend.type_unicode(text)
    assert len(backend.sent) < len(text) / 10
    assert len(backend.sent) == -(-600 // _WIN_ATOMIC_CHUNK_CHARS)


def test_round_trips_the_exact_text(backend):
    text = "Hello, world — naïve café? 123."
    backend.type_unicode(text)
    assert text_of(backend.sent) == text


def test_long_text_round_trips_exactly(backend):
    text = "".join("sentence %d. " % i for i in range(200))
    backend.type_unicode(text)
    assert text_of(backend.sent) == text


# ---------------------------------------------------------------------------
# Surrogate pairs (the latent astral-character bug)
# ---------------------------------------------------------------------------
def test_astral_char_is_one_indivisible_group(backend):
    backend.type_unicode("\U0001F600")     # emoji, outside the BMP
    assert len(backend.sent) == 1
    units = scans(backend.sent[0])
    assert len(units) == 2
    assert 0xD800 <= units[0] <= 0xDBFF    # high surrogate
    assert 0xDC00 <= units[1] <= 0xDFFF    # low surrogate


def test_astral_char_round_trips(backend):
    backend.type_unicode("ok \U0001F600 done")
    assert text_of(backend.sent) == "ok \U0001F600 done"


def test_surrogate_pair_never_straddles_a_chunk_boundary(backend):
    # Put an astral char exactly where a naive length-based split would cut.
    text = "a" * (_WIN_ATOMIC_CHUNK_CHARS - 1) + "\U0001F600" + "b" * 10
    backend.type_unicode(text)
    for array in backend.sent:
        units = scans(array)
        highs = [u for u in units if 0xD800 <= u <= 0xDBFF]
        lows = [u for u in units if 0xDC00 <= u <= 0xDFFF]
        assert len(highs) == len(lows)     # never a half pair in one call
    assert text_of(backend.sent) == text


# ---------------------------------------------------------------------------
# Newlines
# ---------------------------------------------------------------------------
def test_newline_is_a_real_return_keypress(backend):
    backend.type_unicode("\n")
    events = backend.sent[0]
    assert [e.ki.wVk for e in events] == [VK_RETURN, VK_RETURN]
    assert events[1].ki.dwFlags & KEYEVENTF_KEYUP


def test_carriage_return_is_dropped(backend):
    backend.type_unicode("a\r\nb")
    assert text_of(backend.sent) == "ab"   # \r contributes no unicode event


# ---------------------------------------------------------------------------
# The between-chunk gate
# ---------------------------------------------------------------------------
def test_predicate_not_consulted_when_text_fits_one_call(backend):
    calls = []
    backend.type_unicode("short", should_continue=lambda: calls.append(1) or True)
    assert calls == []


def test_delivery_stops_when_the_predicate_goes_false(backend):
    text = "y" * (_WIN_ATOMIC_CHUNK_CHARS * 5)
    complete = backend.type_unicode(text, should_continue=lambda: False)
    assert complete is False
    # exactly the first chunk went out; the rest was withheld
    assert len(backend.sent) == 1
    assert len(text_of(backend.sent)) == _WIN_ATOMIC_CHUNK_CHARS


def test_full_delivery_reports_true(backend):
    assert backend.type_unicode("z" * 400, should_continue=lambda: True) is True


def test_paced_mode_stops_on_the_predicate_too(backend):
    complete = backend.type_unicode("abcdef", delay=0.0001,
                                    should_continue=lambda: False)
    assert complete is False
    assert len(backend.sent) == 1          # one character, then it stopped


# ---------------------------------------------------------------------------
# End-to-end through the policy layer, still without real injection
# ---------------------------------------------------------------------------
class _StubClipboard:
    """Just enough of the clipboard surface for the policy layer."""

    def __init__(self):
        self.text = None

    def install(self, backend):
        backend.borrow_clipboard = lambda text, ready: self._set(text)
        backend.restore_clipboard = lambda snap: None
        backend.clipboard_sequence = lambda: 1
        backend.send_paste = lambda: None
        backend.foreground_window = lambda: 4242
        backend.is_no_target = lambda hwnd: False
        backend.is_blocked = lambda hwnd: False
        backend.modifiers_down = lambda: False
        return backend

    def _set(self, text):
        self.text = text


def test_policy_types_short_text_through_the_real_backend(backend):
    # Reaching the typing path takes BOTH config keys now — keystroke mode
    # alone pastes, because _KEYSTROKE_SAFE_CHARS is 0.
    clip = _StubClipboard().install(backend)
    ins = TextInserter(mode="keystroke", restore_delay=0, backend=clip,
                       long_text_via_paste=False)
    assert ins.insert("a short one") == InsertResult.TYPED
    assert text_of(backend.sent) == "a short one"


def test_policy_diverts_text_away_from_keystrokes(backend):
    # Was "long text": the diversion used to start above 100 characters. It
    # starts at one character now — typing corrupts text in modern Windows
    # apps at any length, so nothing is short enough to be worth typing.
    stub = _StubClipboard()
    ins = TextInserter(mode="keystroke", restore_delay=0,
                       backend=stub.install(backend))
    text = "w" * (_KEYSTROKE_SAFE_CHARS + 1)
    assert ins.insert(text) == InsertResult.PASTED
    assert backend.sent == []              # nothing was typed at all
    assert stub.text == text


# ---------------------------------------------------------------------------
# Who may type into whom: administrator windows
# ---------------------------------------------------------------------------
def test_the_app_knows_whether_it_runs_as_administrator(backend):
    """It never did: Windows refused the question, the app took that for a no,
    and on a computer where everything runs as administrator no text arrived."""
    import ctypes

    ours = backend._token_is_elevated(backend._kernel32.GetCurrentProcess())

    assert ours is not None, "Windows refused to say"
    assert ours == bool(ctypes.windll.shell32.IsUserAnAdmin())
    assert backend._self_elevated() == ours


@pytest.mark.parametrize("we, they, blocked", [
    (False, False, False), (False, True, True), (True, True, False),
    (True, False, False), (False, None, False)])
def test_only_an_administrator_window_above_us_is_out_of_reach(
        backend, monkeypatch, we, they, blocked):
    import os

    monkeypatch.setattr(backend, "_pid_of_window", lambda hwnd: os.getpid())
    monkeypatch.setattr(backend, "_self_elevated", lambda: we)
    monkeypatch.setattr(backend, "_token_is_elevated", lambda process: they)

    assert backend.is_blocked(4242) is blocked
