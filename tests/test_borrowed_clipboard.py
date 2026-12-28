"""A dictation borrows the clipboard. What else can happen in the meantime?

Another program holds the clipboard, the user presses Ctrl+V, a busy program reads it
half a second late. All of that is a matter of moments, so there is a pretend desktop
here, with windows, keys, a clipboard and a clock of its own. The code under test is
the real one: the policy with its thread, the Windows backend up to where it would call
Windows, and the Mac backend on the stand-ins of test_text_inserter_macos.
"""

import heapq
import itertools
import threading

import pytest

from rekounts import text_inserter
from rekounts.text_inserter import (
    CF_UNICODETEXT, InsertResult, TextInserter, _Win32Backend)
from tests.test_text_inserter_macos import _KVK_ANSI_V, FakeAppKit, make_backend
from tests.test_text_inserter_win32 import _as_windows_keeps_it, _Clipboard

MAC_TEXT = FakeAppKit.NSPasteboardTypeString


class Clock:
    """Stands in for ``time`` and ``threading`` in the code under test.

    Threads take turns, and the time moves on when all of them wait. So every run is
    the same, and none takes any time.
    """

    def __init__(self):
        self.now, self._turns, self._count = 0.0, [], itertools.count()

    def monotonic(self):
        return self.now

    def at(self, when, what):
        """Call ``what()`` then. Or let the thread go on that waits for the event."""
        heapq.heappush(self._turns, (when, next(self._count), what))

    def sleep(self, seconds):
        my_turn = threading.Event()
        self.at(self.now + seconds, my_turn)
        self._next()
        assert my_turn.wait(20), "nobody goes on"

    def _next(self):
        while self._turns:
            when, _, what = heapq.heappop(self._turns)
            self.now = max(self.now, when)
            if isinstance(what, threading.Event):
                what.set()
                return
            what()

    def Thread(self, target, args=(), daemon=None):  # noqa: N802
        my_turn = threading.Event()

        def run():
            my_turn.wait()
            try:
                target(*args)
            finally:
                self._next()

        thread = threading.Thread(target=run, daemon=True)
        really_start = thread.start
        thread.start = lambda: (self.at(self.now, my_turn), really_start())
        return thread


class Desk:
    """The user with their windows and keys, and what arrives in which window."""

    def __init__(self, clock, backend):
        self.clock, self.backend = clock, backend
        self.front, self.keys, self.right_button = "A", set(), False
        self.reads_after = 0.005      # how long a window takes to read the clipboard
        self.saving_takes = 0
        self.arrived = []
        self.sent = []                # (when, with which keys held)
        backend.foreground_window = lambda: self.front
        backend.is_no_target = backend.is_blocked = lambda window: False
        backend.right_button_down = lambda: self.right_button
        backend.type_unicode = lambda text, *a, **k: self.arrived.append(
            (self.front, "typed: " + text))

    def at(self, when, what):
        if when <= self.clock.now:
            what()
        else:
            self.clock.at(when, what)

    def _app_pastes(self):
        self.sent.append((self.clock.now, set(self.keys)))
        self.paste()

    def paste(self):
        window = self.front
        self.at(self.clock.now + self.reads_after,
                lambda: self.arrived.append((window, self.read())))

    def press(self, when, *keys):
        self.at(when, lambda: self.hold_keys(self.keys | set(keys)))

    def release(self, when, *keys):
        self.at(when, lambda: self.hold_keys(self.keys - set(keys)))

    def hold_keys(self, keys):
        self.keys = keys

    def click_right(self, when):
        self.at(when, lambda: setattr(self, "right_button", True))
        self.at(when + 0.1, lambda: setattr(self, "right_button", False))

    def paste_by_hand(self, ctrl, v, up):
        self.press(ctrl, "Ctrl")
        self.at(v, self.paste)
        self.release(up, "Ctrl")

    def go_to(self, window, when):
        self.at(when, lambda: setattr(self, "front", window))

    def inserter(self, **options):
        return TextInserter(backend=self.backend, **options)

    def insert(self, text, **options):
        return self.inserter(**options).insert(text)

    def an_hour_later(self):
        self.clock.sleep(3600)
        return self.arrived, self.read()


class WindowsDesk(Desk):
    class Clipboard(_Clipboard):
        """One program at a time. ``intruder`` gets in when we have closed it so often."""

        intruder = (None, None)
        closed = 0

        def OpenClipboard(self):
            after, action = self.intruder
            if after == self.closed:
                self.intruder = (None, None)
                action()
            super().OpenClipboard()

        def CloseClipboard(self):
            super().CloseClipboard()
            self.closed += 1

        def SetClipboardData(self, fmt, data):       # bytes: no Windows needed
            self.data[fmt] = data
            self.changes += 1

        def EnumClipboardFormats(self, after):
            if not after:
                self.desk.clock.sleep(self.desk.saving_takes)
            return super().EnumClipboardFormats(after)

    def __init__(self, clock):
        backend = _Win32Backend.__new__(_Win32Backend)
        super().__init__(clock, backend)
        self.clip = self.Clipboard({CF_UNICODETEXT: _as_windows_keeps_it("old")})
        self.clip.desk = self
        backend._clip, backend._put = self.clip, self.clip.SetClipboardData
        backend.clipboard_sequence = lambda: self.clip.changes
        backend.modifiers_down = lambda: bool(self.keys)
        backend.send_paste = self._app_pastes

    def read(self):
        return self.clip.data[CF_UNICODETEXT].decode("utf-16-le").rstrip("\0")

    def copy(self, text):
        self.clip.data = {CF_UNICODETEXT: _as_windows_keeps_it(text)}
        self.clip.changes += 5

    def hold(self, start, end):
        """Another program has the clipboard open."""
        self.at(start, lambda: setattr(self.clip, "busy", float("inf")))
        self.at(end, lambda: setattr(self.clip, "busy", 0))

    def refuse_our_text(self):
        def put(fmt, data):
            self.backend._put = self.clip.SetClipboardData
            raise MemoryError("no memory for the clipboard")
        self.backend._put = put


class MacDesk(Desk):
    CODES = {"Ctrl": 59, "Win": 55, "Shift": 56}

    def __init__(self, clock):
        backend, self.quartz, self.clip = make_backend()
        super().__init__(clock, backend)
        self.copy("old")
        post = self.quartz.CGEventPost
        self.quartz.CGEventPost = lambda tap, event: (
            post(tap, event), self._posted(event))
        save = backend.backup_clipboard
        backend.backup_clipboard = lambda: (save(), clock.sleep(self.saving_takes))[0]

    def read(self):
        return self.clip.pasteboardItems()[0].dataForType_(MAC_TEXT)

    def copy(self, text):
        self.clip.clearContents()
        self.clip.setString_forType_(text, MAC_TEXT)

    def refuse_our_text(self):
        self.clip.setString_forType_ = lambda text, kind: False

    def hold_keys(self, keys):
        super().hold_keys(keys)
        self.quartz.hold(*(self.CODES[key] for key in keys))

    def _posted(self, event):
        if event.keycode == _KVK_ANSI_V and event.down:
            self._app_pastes()


def _desk(kind, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(text_inserter, "time", clock)
    monkeypatch.setattr(text_inserter, "threading", clock, raising=False)
    monkeypatch.setattr(TextInserter, "_on_loan", False, raising=False)
    desk = kind(clock)
    yield desk
    desk.an_hour_later()              # leave no thread behind


@pytest.fixture(params=[WindowsDesk, MacDesk], ids=["windows", "mac"])
def desk(request, monkeypatch):
    yield from _desk(request.param, monkeypatch)


@pytest.fixture
def windows(monkeypatch):
    yield from _desk(WindowsDesk, monkeypatch)


@pytest.fixture
def mac(monkeypatch):
    yield from _desk(MacDesk, monkeypatch)


# --------------------------------------------------------------------------
# Our text stays long enough, and goes when the user wants their own copy
# --------------------------------------------------------------------------
@pytest.mark.parametrize("seconds", [0.3, 0.6, 0.9])
def test_a_busy_program_still_gets_the_words(desk, seconds):
    """After 0.2 s it got what had been copied before, instead of the words."""
    desk.reads_after = seconds
    assert desk.insert("words") == InsertResult.PASTED
    assert desk.an_hour_later() == ([("A", "words")], "old")


def test_nobody_waits_for_that(desk):
    desk.insert("words")
    assert desk.clock.now < 0.05


@pytest.mark.parametrize("seconds", [0.3, 0.5, 0.8])
def test_the_users_own_paste_gets_their_own_copy(desk, seconds):
    desk.paste_by_hand(seconds, seconds + 0.05, seconds + 0.1)
    desk.insert("words")
    assert desk.an_hour_later() == ([("A", "words"), ("A", "old")], "old")


@pytest.mark.parametrize("seconds", [0.05, 0.4])
def test_and_so_does_paste_from_the_right_click_menu(desk, seconds):
    """Also when the click is over before the words may go."""
    desk.click_right(seconds)
    desk.at(seconds + 0.4, desk.paste)
    desk.insert("words")
    assert desk.an_hour_later() == ([("A", "words"), ("A", "old")], "old")


def test_a_key_pressed_at_once_does_not_take_the_words_away(desk):
    desk.reads_after = 0.15
    desk.press(0.01, "Ctrl")
    desk.insert("words")
    assert desk.an_hour_later() == ([("A", "words")], "old")


def test_what_is_copied_meanwhile_stays(desk):
    desk.at(0.5, lambda: desk.copy("new"))
    desk.insert("words")
    assert desk.an_hour_later() == ([("A", "words")], "new")


# --------------------------------------------------------------------------
# The next text, new settings, quitting
# --------------------------------------------------------------------------
@pytest.mark.parametrize("settings_saved_in_between", [False, True])
def test_two_texts_in_a_row(desk, settings_saved_in_between):
    """The second must not save the first one as what the user had copied. Saving the
    settings builds a new inserter, and that must know too."""
    desk.reads_after = 0.6
    first = desk.inserter()
    second = desk.inserter() if settings_saved_in_between else first
    assert first.insert("one") == second.insert("two") == InsertResult.PASTED
    assert desk.sent[1][0] < 1.1      # and a Mac's Command key is not waited for
    assert desk.an_hour_later() == ([("A", "one"), ("A", "two")], "old")


def test_the_second_text_goes_to_where_the_user_is_by_then(desk):
    desk.go_to("B", 0.5)
    ins = desk.inserter()
    ins.insert("one")
    assert ins.insert("two") == InsertResult.PASTED
    assert desk.an_hour_later()[0] == [("A", "one"), ("B", "two")]


def test_quitting_gives_the_clipboard_back_first(desk):
    ins = desk.inserter()
    ins.insert("words")
    ins.finish()
    assert desk.read() == "old"       # the thread ends with the app
    assert desk.clock.now < 1.1


@pytest.mark.parametrize("hangs", [False, True])
def test_quitting_does_not_wait_forever(windows, hangs):
    windows.hold(0.5, 1000)
    if hangs:                         # Windows itself does not answer
        windows.backend.restore_clipboard = lambda saved: windows.clock.sleep(1000)
    ins = windows.inserter()
    ins.insert("words")
    ins.finish()
    assert windows.clock.now < 7


def test_no_thread_to_be_had(desk):
    def refuse(**kwargs):
        raise RuntimeError("can't start new thread")

    desk.clock.Thread = refuse
    assert desk.insert("words") == InsertResult.PASTED
    assert desk.read() == "old"
    assert desk.an_hour_later()[0] == [("A", "words")]


# --------------------------------------------------------------------------
# While we wait, nothing of ours is on the clipboard
# --------------------------------------------------------------------------
@pytest.mark.parametrize("window", ["A", "B"])
def test_a_paste_by_hand_while_another_program_holds_the_clipboard(windows, window):
    """The words were on it already while we waited for Ctrl to come up. The user pasted
    them too: twice into the same window, or into one they were not meant for."""
    windows.hold(0, 0.25)
    windows.go_to(window, 0.18)
    windows.paste_by_hand(0.21, 0.33, 0.4)
    result = windows.insert("words")
    arrived, left = windows.an_hour_later()
    assert left == "old"
    if window == "A":
        assert (result, arrived) == ("pasted", [("A", "old"), ("A", "words")])
    else:
        assert (result, arrived) == ("no_target", [("B", "old")])


def test_a_paste_by_hand_while_we_save_a_large_picture(desk):
    desk.saving_takes = 0.5
    desk.paste_by_hand(0.3, 0.6, 0.8)
    assert desk.insert("words") == InsertResult.PASTED
    assert desk.an_hour_later() == ([("A", "old"), ("A", "words")], "old")


def test_the_paste_waits_for_a_dictation_that_began_meanwhile(windows):
    """Ctrl+V while the hotkey is held is Win+Ctrl+V: the words never arrived."""
    windows.hold(0, 0.5)
    windows.press(0.2, "Ctrl", "Win")
    windows.release(9, "Ctrl", "Win")
    assert windows.insert("words", still_dictating=lambda: 0.2 < windows.clock.now < 9
                          ) == InsertResult.PASTED
    (when, held), = windows.sent
    assert when >= 9 and not held


# --------------------------------------------------------------------------
# A key that stays down: a finger resting on Shift, or a Win key that Windows
# wrongly believes is held
# --------------------------------------------------------------------------
@pytest.mark.parametrize("pressed_at", [0, 0.1])
def test_a_key_that_stays_down_does_not_keep_the_words_back(windows, pressed_at):
    """Before the first try, or between the first and the second. It is waited for
    once, 2 seconds, and not again each time."""
    windows.hold(0, 0.25)
    windows.saving_takes = 0.08
    windows.press(pressed_at, "Shift")
    assert windows.insert("words") == InsertResult.PASTED
    assert windows.clock.now < 2.6
    assert windows.an_hour_later() == ([("A", "words")], "old")


def test_unless_the_user_is_talking_again(windows):
    """Then it is not only that key, it is the hotkey."""
    windows.press(0, "Shift")
    windows.hold(1.9, 2.4)            # the first try after the 2 seconds
    windows.press(2.1, "Ctrl", "Win")
    windows.release(9, "Ctrl", "Win")
    assert windows.insert("words", still_dictating=lambda: 2.1 < windows.clock.now < 9
                          ) == InsertResult.PASTED
    (when, held), = windows.sent
    assert when >= 9 and held == {"Shift"}


# --------------------------------------------------------------------------
# What another program copies stays, and nothing of the user's gets lost
# --------------------------------------------------------------------------
@pytest.mark.parametrize("holds_on_for", [0, 1.25])
@pytest.mark.parametrize("before_our", [1, 2])
def test_what_another_program_copies_just_before_us_stays(
        windows, before_our, holds_on_for):
    """It came in between saving and filling. The older copy was given back over it."""
    def copy():
        windows.copy("new")
        if holds_on_for:
            windows.clip.busy = float("inf")
            windows.at(windows.clock.now + holds_on_for,
                       lambda: setattr(windows.clip, "busy", 0))

    windows.clip.intruder = (before_our - 1, copy)
    result = windows.insert("words")
    # A whole second without the clipboard: then the words are typed.
    typed = before_our == 1 and holds_on_for
    assert result == ("typed" if typed else "pasted")
    assert windows.an_hour_later() == (
        [("A", "typed: words" if typed else "words")], "new")


def test_what_is_copied_while_a_mac_saves_stays(mac):
    """Nobody can keep the clipboard to themselves there."""
    mac.saving_takes = 0.5
    mac.at(0.3, lambda: mac.copy("new"))
    assert mac.insert("words") == InsertResult.PASTED
    assert mac.an_hour_later() == ([("A", "words")], "new")


def test_a_clipboard_that_stays_busy_is_left_alone(windows):
    windows.hold(0, 3)
    assert windows.insert("words") == InsertResult.TYPED
    assert windows.clip.changes == 0
    assert windows.clock.now < 1.1


def test_if_our_text_does_not_go_in_the_old_one_is_back_at_once(desk):
    desk.refuse_our_text()
    assert desk.insert("words") == InsertResult.TYPED
    if isinstance(desk, WindowsDesk):
        assert desk.clip.closed == 1  # in the same opening: nobody saw it empty
        assert desk.read() == "old"
    assert desk.arrived == [("A", "typed: words")]


def test_a_refused_paste_gives_the_clipboard_back_before_the_words_are_typed(desk):
    def refuse():
        raise OSError("SendInput refused")

    desk.backend.send_paste = refuse
    desk.backend.type_unicode = lambda text, *a, **k: desk.arrived.append(desk.read())
    assert desk.insert("words") == InsertResult.TYPED
    assert desk.arrived == ["old"]


def test_programs_that_hold_it_one_after_the_other_when_it_goes_back(windows):
    """We gave up after a second, and what the user had copied was gone."""
    windows.hold(0.15, 4.5)
    ins = windows.inserter()
    assert ins.insert("one") == ins.insert("two") == InsertResult.PASTED
    assert windows.an_hour_later() == ([("A", "one"), ("A", "two")], "old")
