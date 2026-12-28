"""Reliable, safe text insertion for Rekounts.

Public interface (unchanged for callers):

    TextInserter(mode="paste", ...).insert(text) -> InsertResult

`insert()` now RETURNS an outcome (see :class:`InsertResult`) instead of None so
the controller/history layer can record every dictation and keep it recoverable
even when pasting wasn't possible. The value is a ``str`` subclass, so existing
code that ignores the return keeps working and history can store it directly.

Design notes / why this file is shaped this way
------------------------------------------------
All platform-specific work lives behind a small backend object
(:class:`_Win32Backend` on Windows, :class:`_MacBackend` on macOS,
:class:`_NullBackend` elsewhere / on import failure). This keeps the policy in
:class:`TextInserter` fully unit-testable with a fake backend, and kept the
macOS backend a pure slot-in with no policy changes.

Robustness measures (each maps to an audited failure mode):
  * Clipboard backup/restore uses the native Win32 clipboard and preserves ALL
    reasonable formats (text, images via CF_DIB, files via CF_HDROP, and any
    registered format such as HTML/RTF) — not just text like pyperclip did.
  * Restore only happens if the clipboard still holds OUR text (checked via
    GetClipboardSequenceNumber), so we never clobber something the user copied
    between paste and restore.
  * What was copied is saved, and our text put there, in one opening of the
    clipboard, and the keys and the window are checked inside it. While another
    program keeps us waiting, nothing of ours is there for the user to paste.
  * Our text stays on the clipboard for up to a second after insert() has
    returned, because a busy program reads it late: when it was 0.2 s, one got
    what had been copied before instead of the words. It goes earlier when the
    user reaches for a modifier key or the right mouse button, since what they
    want to paste is their own copy.
  * Before synthesizing Ctrl+V we wait (bounded) for the user to release any
    physical modifier keys, so a held push-to-talk chord (e.g. Ctrl+Win) can't
    turn Ctrl+V into Ctrl+Win+V (the clipboard-history popup).
  * Elevated (admin) target windows are detected; a non-admin process cannot
    inject into them (Windows UIPI), so we return BLOCKED instead of silently
    doing nothing.
  * The foreground window is captured and re-checked; if focus moved, we abort
    with NO_TARGET rather than dumping text into the wrong app.
  * The keystroke path uses SendInput + KEYEVENTF_UNICODE (ctypes) instead of
    pynput's character typing (the documented drop-chars failure mode on Windows).
  * Synthesized keystrokes are sent in atomic batches, and text long enough to
    be unsafe that way is delivered through the clipboard instead — see below.
  * Text that cannot be delivered at all is reported as such, so the app can
    tell the user plainly. It is never written to the clipboard — see below.

Why long text is not typed (measured, not assumed)
--------------------------------------------------
Sending a transcript as synthesized keystrokes cannot be made reliable on
Windows, and the fix for the v0.3.0 corruption bug had to account for that.

SendInput is atomic only in the sense that no other thread's events are
interleaved into the array being *inserted*. It says nothing about *delivery*:
the events queue up and the target app consumes them over the following
seconds, each one dispatched against whatever the keyboard and focus state are
at the moment it is consumed. SendInput also runs far ahead of the app
consuming it, so by the time the user touches a key we have already committed
text we can neither retract nor validate.

Measured with ``tools/injection_harness.py`` on a 1351-character passage:
holding Alt for half a second part-way through destroyed 777 characters when
the whole message went out as one giant atomic call, and still 503 with small
chunks plus revalidation between them. Switching apps mid-delivery lost 1199
characters and sprayed 1225 of them into the window the user had moved to.
There is no chunk size that fixes this — the producer/consumer gap is the
defect, not the call granularity.

A clipboard paste has no such gap: the target pulls the entire string in one
operation, so it is all-or-nothing by construction. The same abuse that
destroyed most of the message leaves a pasted transcript byte-exact. So in
keystroke mode the text is handed over via the clipboard, falling back to
typing only if the clipboard/paste calls themselves raise. Users whose app
ignores Ctrl+V can turn the escalation off entirely (``long_text_via_paste``,
now a config.json key — see below).

Short text is NOT safe to type either — the mode is no longer offered
-------------------------------------------------------------------
:data:`_KEYSTROKE_SAFE_CHARS` was 100, justified by an argument about exposure
time: below the threshold, typing is committed in a few tens of milliseconds,
so there is barely any window for the user to hold a modifier or change focus.
That argument is WRONG, and a 2026-07-28 bug report disproved it.

A 48-character dictation — well under the threshold, therefore typed — arrived
in Windows 11's Notepad as the first word followed by a run of identical dots,
one per remaining character. The same text pasted into the same app is perfect,
and so is every other app in the report (the Scratchpad, browsers, AI chat
fields).

The mechanism is the target app's input stack, not elapsed time.
``KEYEVENTF_UNICODE`` does not deliver a character; it synthesizes a VK_PACKET
(0xE7) key event carrying the code unit. Classic Win32 controls translate
VK_PACKET into WM_CHAR through TranslateMessage and get the character. Windows
11's Notepad was rebuilt as a WinUI/XAML app, and that input pipeline mishandles
fast VK_PACKET bursts: unresolved packets are drawn as a placeholder glyph. It
happens to be the only WinUI-rebuilt text app in that report, so it is the one
that was noticed — every modern XAML app is exposed the same way.

Nothing about this scales with length. There is no character count at which
VK_PACKET becomes safe in a XAML app, so no threshold can be tuned to fix it.
That is why "Insert text by" is no longer a row in Settings: offering typing
beside pasting presented a broken option as an equal choice, and a user who
picked it got silently corrupted dictations in an app that gave no error.

Two settings, two coherent behaviours (the middle one is gone)
--------------------------------------------------------------
Hiding the UI toggle was not the whole fix, because the broken configuration
was still reachable by hand. ``insertion_mode="keystroke"`` with
``long_text_via_paste`` at its default of True used to mean: short text TYPED
(corrupts in Notepad, the bug above) and long text PASTED (delivers nothing in
the paste-refusing app that is the only reason to choose keystroke mode). It
failed in both directions at once and served nobody.

:data:`_KEYSTROKE_SAFE_CHARS` is therefore 0, which collapses that middle case
into the safe one. What remains:

  ==================== ==================== ============================
  insertion_mode       long_text_via_paste  behaviour
  ==================== ==================== ============================
  ``"paste"``          (not consulted)      everything via the clipboard
  ``"keystroke"``      True (default)       everything via the clipboard
  ``"keystroke"``      False                everything typed literally
  ==================== ==================== ============================

So a user in a paste-refusing app (Windows Terminal, PuTTY, some VM windows)
sets BOTH keys. That is one more line of config than before, and it is the
line that actually describes what they want: type it out, all of it, and
accept what typing costs. The keystroke path is deliberately still here and
still tested — it is the only answer when a paste fails silently and
undetectably (see below).

Both keys are config-file-only now, like ``beam_size`` and ``preroll_seconds``
— reachable by someone who has read what they are trading away, not offered to
someone browsing Settings.

An undelivered dictation goes to History, not the clipboard
-----------------------------------------------------------
Nothing focused? An admin window? The insertion reports the outcome and the app
says so plainly; the transcript is already in History on the dashboard, where
the user can copy it. We do NOT park it on the clipboard as a consolation.
Overwriting whatever someone had copied — silently, since the production
inserter has no notice hook — is the same class of bug this module spends most
of its length preventing, and the dashboard is a better answer than a clipboard
the user never asked us to touch. The only clipboard write in normal operation
is the borrowed-and-restored one on the paste path.

Whether a paste actually landed cannot be verified
--------------------------------------------------
:attr:`InsertResult.PASTED` means "the clipboard was set and Ctrl+V was
delivered to the target", NOT "the target inserted the text". Windows exposes no
sound signal for the latter, and none of the candidates survives scrutiny:

  * There is no API that reports whether an app acted on WM_PASTE / Ctrl+V.
  * Delayed clipboard rendering (SetClipboardData with a NULL handle and a
    WM_RENDERFORMAT handler) proves only that SOMEBODY read the clipboard —
    every clipboard-history tool on the machine does, so it false-positives.
  * Diffing the target's text through UI Automation needs COM, can block, and
    is unavailable for exactly the surfaces (browsers, Electron, terminals)
    where paste refusal actually happens.

We therefore do not guess. Keystroke mode exists for paste-refusing apps, and
``long_text_via_paste=False`` is what makes it literal — both are set by hand,
because only the user knows their app swallows Ctrl+V without complaining.

"Is a text field focused?" — decision & limits
----------------------------------------------
There is no cheap, universal Windows API for "the focused element accepts text":
  * UI Automation (IUIAutomation.GetFocusedElement -> CurrentControlType) is the
    closest, but it needs COM, can block, and browsers/Electron/UWP report control
    types inconsistently (many editable surfaces don't advertise Edit/Document).
  * GetGUIThreadInfo(...).hwndCaret only works for classic Win32 controls that
    create a *system* caret; modern apps draw their own caret, so it yields
    constant false negatives.
Robust field-level detection isn't achievable without heavy/unreliable deps, so we
DON'T attempt it. Instead we detect only the clear-cut "no target" cases cheaply
(no foreground window, or focus is the desktop/taskbar/alt-tab surface) and
otherwise attempt the paste and report the outcome honestly. History is the safety
net either way. See the PR for the full rationale.
"""

import logging
import sys
import threading
import time
from enum import Enum

log = logging.getLogger(__name__)


class InsertResult(str, Enum):
    """Outcome of an :meth:`TextInserter.insert` call.

    ``str`` subclass so ``result == "pasted"`` works and history can store it raw.
    """

    PASTED = "pasted"        # Ctrl+V delivered to the target (see _do_paste caveat)
    TYPED = "typed"          # text sent via synthesized keystrokes
    NO_TARGET = "no_target"  # no text surface focused / focus changed
    BLOCKED = "blocked"      # target is elevated (admin) — UIPI blocks injection
    PERMISSION_DENIED = "permission_denied"  # macOS Accessibility consent missing
    INTERRUPTED = "interrupted"  # typing stopped mid-way: modifiers stayed held
    FAILED = "failed"        # an unexpected error prevented insertion
    SKIPPED = "skipped"      # nothing to insert (empty text)

    def __str__(self) -> str:  # so f"{result}" / logging shows "pasted", not the enum repr
        return self.value


# Outcomes where the text never reached the user's cursor. These are the cases
# the user has to be told about: the transcript is in History, on the dashboard,
# ready to copy — the app deliberately does not touch their clipboard to do it.
_UNDELIVERED = frozenset({
    InsertResult.NO_TARGET,
    InsertResult.BLOCKED,
    InsertResult.PERMISSION_DENIED,
    InsertResult.INTERRUPTED,
    InsertResult.FAILED,
})


# The ONE table of wording for a dictation that did not reach the cursor.
#
# There used to be two — this one and a second in AppController — and they
# drifted. The controller's was the one users actually saw (the app builds its
# inserter with on_notice=None), it branched only on whether the text had been
# parked, and so it said "no text field was focused" no matter what had gone
# wrong. Wrong for an elevated window, and actively harmful for INTERRUPTED,
# where a field WAS focused and part of the sentence is already sitting in it:
# a user who believes nothing landed copies from the dashboard and pastes a
# duplicate on top.
_UNDELIVERED_MESSAGES = {
    InsertResult.NO_TARGET.value:
        "No text field was focused — the transcript is in History, ready to copy.",
    InsertResult.BLOCKED.value:
        "Can't type into an admin window — the transcript is in History, ready "
        "to copy.",
    InsertResult.PERMISSION_DENIED.value:
        "macOS hasn't allowed text insertion. Open Permissions… from the menu "
        "bar and enable Accessibility. The transcript is in History, ready to copy.",
    InsertResult.INTERRUPTED.value:
        "Typing stopped part-way — a key was still held down. Part of it is "
        "already in the field; the whole transcript is in History, ready to copy.",
    InsertResult.FAILED.value:
        "Couldn't insert the dictated text — it's in History, ready to copy.",
}
_UNDELIVERED_FALLBACK = (
    "The dictation couldn't be inserted — it's in History, ready to copy.")


def undelivered_message(outcome) -> str:
    """Human wording for ``outcome``, for a dictation that did not land.

    Public because the notice the user actually sees is raised by the
    controller, not by :attr:`TextInserter.on_notice` (which is None in the
    app). Both go through here so the strings cannot drift apart again.

    ``outcome`` is matched by its string value, so a plain token, a bare False
    from a legacy inserter, or an outcome this module has not met yet all
    degrade to the generic wording instead of raising.
    """
    key = str(getattr(outcome, "value", outcome)).strip().lower()
    return _UNDELIVERED_MESSAGES.get(key, _UNDELIVERED_FALLBACK)


def describe_delivery(mode, long_text_via_paste=True) -> str:
    """One line answering "how does a dictation actually reach the cursor?".

    For the diagnostics block in a feedback report. It lives HERE, next to the
    policy in :meth:`TextInserter._do_keystroke`, for the same reason
    :func:`undelivered_message` does: the last time this module's behaviour was
    described somewhere else, the two drifted and users were shown the wrong
    thing for months.

    It also has to read BOTH keys. The 2026-07-28 Notepad bug was diagnosed
    from a report that named only ``insertion_mode``, and that is genuinely
    half the answer — ``keystroke`` means "pastes" or "types" depending on
    ``long_text_via_paste``, and those are opposite behaviours. A maintainer
    reading "types literally" next to "my text came out as dots" has the whole
    diagnosis in one line.

    Argument coercion deliberately mirrors ``__main__._build_inserter`` (plain
    truthiness on the switch), so this describes what the app WOULD do with
    these values, including for a hand-edited config that put something odd in
    the file.

    ASCII only, deliberately — see the test that pins it. This sentence's whole
    job is to be copied by a non-technical user into somewhere we do not
    control: a mail client, a terminal, an issue form. The app's own Save
    writes UTF-8, but nothing downstream of the clipboard promises to, and the
    rest of the block is plain ASCII. A prettier arrow is not worth being the
    one field that can arrive as mojibake in a bug report.
    """
    if str(mode).strip().lower() != "keystroke":
        return "paste"
    if long_text_via_paste:
        return "keystroke, but pastes anyway (long_text_via_paste is on)"
    return "keystroke - types literally"


# ---------------------------------------------------------------------------
# Windows constants (kept local so the module has no hard pywin32 import at top)
# ---------------------------------------------------------------------------
CF_UNICODETEXT = 13
VK_CONTROL = 0x11
VK_MENU = 0x12      # Alt
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_RETURN = 0x0D
VK_V = 0x56

# Clipboard formats backed by GDI/OLE handles that pywin32 cannot round-trip by
# value. We skip these on backup/restore; images still survive via CF_DIB and
# files via CF_HDROP, which DO round-trip.
_SKIP_CLIPBOARD_FORMATS = {
    2,      # CF_BITMAP        (use CF_DIB instead)
    3,      # CF_METAFILEPICT
    9,      # CF_PALETTE
    14,     # CF_ENHMETAFILE
    0x80,   # CF_OWNERDISPLAY
    0x82,   # CF_DSPBITMAP
    0x83,   # CF_DSPMETAFILEPICT
    0x8E,   # CF_DSPENHMETAFILE
}

# Foreground "windows" that are not a place text can land.
_NO_TARGET_CLASSES = {
    "Progman",                  # desktop
    "WorkerW",                  # desktop wallpaper host
    "Shell_TrayWnd",            # taskbar
    "Shell_SecondaryTrayWnd",   # secondary-monitor taskbar
    "DV2ControlHost",           # start menu / search flyout
    "MultitaskingViewFrame",    # task view
    "ForegroundStaging",        # alt-tab
    "XamlExplorerHostIslandWindow",  # alt-tab / task view (Win11)
}


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------
class _NotReady(Exception):
    """A key went down or something else changed. Nothing was touched; look again."""


class _Backend:
    """What works the same way wherever a clipboard cannot be kept to oneself."""

    def borrow_clipboard(self, text, ready):
        """Put ``text`` on the clipboard; return what was there before.

        ``ready()`` is asked at the last moment, because saving can take a while.
        If it says no, or if something new was copied meanwhile, nothing is
        touched (:class:`_NotReady`).
        """
        seen = self.clipboard_sequence()
        saved = self.backup_clipboard()
        if not ready() or self.clipboard_sequence() != seen:
            raise _NotReady
        try:
            self.set_clipboard_text(text)
        except Exception:
            self.restore_clipboard(saved)
            raise
        return saved


class _NullBackend(_Backend):
    """Fallback backend for non-Windows or when the Win32 layer is unavailable.

    Preserves the app's original best-effort behavior (pyperclip + pynput) so the
    module never hard-fails; the guards degrade to no-ops.
    """

    available = False

    def __init__(self):
        self._kb = None
        self._pyperclip = None
        try:
            from pynput.keyboard import Controller
            self._kb = Controller()
        except Exception:  # pragma: no cover - only when pynput missing
            pass
        try:
            import pyperclip
            self._pyperclip = pyperclip
        except Exception:  # pragma: no cover
            pass

    # --- window / focus ---
    def foreground_window(self):
        return None

    def is_no_target(self, hwnd):
        return False

    def is_blocked(self, hwnd):
        return False

    # --- modifiers ---
    def modifiers_down(self):
        return False

    def right_button_down(self):
        return False

    # --- clipboard ---
    def clipboard_sequence(self):
        return None

    def backup_clipboard(self):
        if self._pyperclip is None:
            return None
        try:
            return {"__text__": self._pyperclip.paste()}
        except Exception:
            return None

    def restore_clipboard(self, snapshot):
        if snapshot is None or self._pyperclip is None:
            return
        try:
            self._pyperclip.copy(snapshot.get("__text__", ""))
        except Exception:
            pass

    def set_clipboard_text(self, text):
        if self._pyperclip is None:
            raise RuntimeError("no clipboard available")
        self._pyperclip.copy(text)

    # --- input synthesis ---
    def send_paste(self):
        if self._kb is None:
            raise RuntimeError("no keyboard available")
        from pynput.keyboard import Key
        with self._kb.pressed(Key.ctrl):
            self._kb.press("v")
            self._kb.release("v")

    def type_unicode(self, text, delay=0.0, should_continue=None):
        if self._kb is None:
            raise RuntimeError("no keyboard available")
        self._kb.type(text)


# macOS virtual key codes (kVK_*, Carbon HIToolbox — stable hardware codes).
_KVK_ANSI_V = 9
_KVK_RETURN = 36
# Left/right modifier keycodes, polled by modifiers_down(): a held push-to-talk
# chord (e.g. Ctrl+Cmd) would otherwise turn the synthesized Cmd+V into
# Ctrl+Cmd+V in the target app.
_KVK_MODIFIERS = (
    54, 55,   # right/left Command
    56, 60,   # left/right Shift
    58, 61,   # left/right Option
    59, 62,   # left/right Control
)
# CGEventKeyboardSetUnicodeString caps the string per event; 20 UTF-16 units is
# the commonly-safe chunk (Apple's own samples use small chunks).
_MAC_UNICODE_CHUNK = 20


class _MacBackend(_Backend):
    """macOS backend built on Quartz (CoreGraphics events) + AppKit (NSPasteboard).

    Requires the pyobjc Quartz/Cocoa frameworks (already pulled in by pynput's
    darwin extra). Synthesized events need the user's **Accessibility** consent;
    without it macOS drops them silently — rekounts.permissions surfaces that at
    startup so it never looks like a broken app.

    Capability map (mirrors _Win32Backend's contract):
      * foreground "window"  -> the frontmost application's pid (NSWorkspace).
        There is no cheap stable per-window handle across apps on macOS; the
        frontmost app is the right granularity for "did focus move while we
        transcribed" and is what Cmd+V lands in anyway.
      * clipboard sequence   -> NSPasteboard.changeCount (bumps on every write,
        exactly like GetClipboardSequenceNumber).
      * clipboard backup     -> every type of every pasteboard item, restored
        via new NSPasteboardItems — images/RTF/files survive, not just text.
      * paste                -> a Cmd+V keyboard event pair posted at the HID
        tap with the Command flag set on the events themselves (no separate
        modifier press to get stuck).
      * typing               -> CGEventKeyboardSetUnicodeString in small
        chunks; newline is sent as a real Return keycode like the Windows path.
      * is_blocked           -> always False: macOS has no UIPI equivalent
        (Accessibility consent is all-or-nothing and reported at startup).
    """

    available = True

    def __init__(self, quartz=None, appkit=None, accessibility=None):
        if quartz is None:
            import Quartz as quartz
        if appkit is None:
            import AppKit as appkit
        self._q = quartz
        self._ak = appkit
        self._pasteboard = appkit.NSPasteboard.generalPasteboard()
        self._accessibility = accessibility

    # Our Cmd+V leaves macOS believing that Command is held, until somebody touches a
    # modifier key. So the paste notes how often that had happened, and whether one
    # was down. For all backends together: saving the settings builds a new one.
    _at_paste = None

    # -- window / focus -----------------------------------------------------
    def foreground_window(self):
        try:
            app = self._ak.NSWorkspace.sharedWorkspace().frontmostApplication()
            if app is None:
                return None
            return int(app.processIdentifier())
        except Exception:
            return None

    def is_no_target(self, hwnd):
        # No frontmost app at all is the only clear-cut "text cannot land
        # anywhere" case; everything else gets an honest paste attempt.
        return not hwnd

    def is_blocked(self, hwnd):
        return False

    def insertion_permission(self):
        # Check at delivery time too: a grant can be revoked after startup,
        # and macOS silently drops posted events rather than raising an error.
        from rekounts.permissions import _probe_accessibility
        return (self._accessibility or _probe_accessibility)()

    # -- modifiers ----------------------------------------------------------
    def _modifier_events(self):
        """How often a modifier key went down or up so far, or None if unknown."""
        try:
            return int(self._q.CGEventSourceCounterForEventType(
                self._q.kCGEventSourceStateHIDSystemState,
                self._q.kCGEventFlagsChanged))
        except Exception:
            return None

    def modifiers_down(self):
        noted = _MacBackend._at_paste
        if noted is not None:
            events, down = noted
            if events is not None and events == self._modifier_events():
                return down
            _MacBackend._at_paste = None
        try:
            state = self._q.kCGEventSourceStateHIDSystemState
            for code in _KVK_MODIFIERS:
                if self._q.CGEventSourceKeyState(state, code):
                    return True
            return False
        except Exception:
            return False

    def right_button_down(self):
        try:
            return bool(self._q.CGEventSourceButtonState(
                self._q.kCGEventSourceStateHIDSystemState,
                self._q.kCGMouseButtonRight))
        except Exception:
            return False

    # -- clipboard ----------------------------------------------------------
    def clipboard_sequence(self):
        try:
            return int(self._pasteboard.changeCount())
        except Exception:
            return None

    def backup_clipboard(self):
        try:
            items = self._pasteboard.pasteboardItems() or []
            snapshot = []
            for item in items:
                data = {}
                for t in (item.types() or []):
                    try:
                        payload = item.dataForType_(t)
                        if payload is not None:
                            data[str(t)] = payload
                    except Exception:
                        pass   # a type that can't be read by value; skip it
                if data:
                    snapshot.append(data)
            return snapshot
        except Exception:
            return None

    def restore_clipboard(self, snapshot):
        if snapshot is None:
            return
        try:
            items = []
            for entry in snapshot:
                item = self._ak.NSPasteboardItem.alloc().init()
                for t, payload in entry.items():
                    try:
                        item.setData_forType_(payload, t)
                    except Exception:
                        pass   # best-effort per type
                items.append(item)
            self._pasteboard.clearContents()
            if items:
                self._pasteboard.writeObjects_(items)
        except Exception:
            pass   # best-effort, like the Win32 restore

    def set_clipboard_text(self, text):
        self._pasteboard.clearContents()
        ok = self._pasteboard.setString_forType_(
            text, self._ak.NSPasteboardTypeString)
        if not ok:
            raise RuntimeError("NSPasteboard rejected the text")

    # -- input synthesis ----------------------------------------------------
    def _post(self, event):
        self._q.CGEventPost(self._q.kCGHIDEventTap, event)

    def send_paste(self):
        """Synthesize a clean Cmd+V (physical modifiers already released)."""
        q = self._q
        down = q.CGEventCreateKeyboardEvent(None, _KVK_ANSI_V, True)
        up = q.CGEventCreateKeyboardEvent(None, _KVK_ANSI_V, False)
        # The Command flag rides on the V events themselves, so there is no
        # separate synthetic modifier press that could be left stuck down. macOS
        # goes on reporting one all the same; see _at_paste.
        q.CGEventSetFlags(down, q.kCGEventFlagMaskCommand)
        q.CGEventSetFlags(up, q.kCGEventFlagMaskCommand)
        _MacBackend._at_paste = self._modifier_events(), self.modifiers_down()
        self._post(down)
        self._post(up)

    def _send_keycode(self, code):
        q = self._q
        self._post(q.CGEventCreateKeyboardEvent(None, code, True))
        self._post(q.CGEventCreateKeyboardEvent(None, code, False))

    def _send_text_chunk(self, chunk):
        q = self._q
        # Length is in UTF-16 code units (what CGEventKeyboardSetUnicodeString
        # expects), not Python characters — astral-plane chars count as two.
        units = len(chunk.encode("utf-16-le")) // 2
        down = q.CGEventCreateKeyboardEvent(None, 0, True)
        q.CGEventKeyboardSetUnicodeString(down, units, chunk)
        up = q.CGEventCreateKeyboardEvent(None, 0, False)
        q.CGEventKeyboardSetUnicodeString(up, units, chunk)
        self._post(down)
        self._post(up)

    def type_unicode(self, text, delay=0.0, should_continue=None):
        # Mirror the Windows path: \r dropped, \n as a real Return keycode
        # (many apps ignore a "typed" newline character), the rest in unicode
        # chunks that need no keymap and survive any layout.
        #
        # Unlike Windows there is no atomic multi-event post on macOS — Quartz
        # events are posted one at a time — so this path is chunked by nature.
        # ``should_continue`` is honoured between chunks so a focus change at
        # least stops the remainder rather than spraying it into another app.
        for line_i, line in enumerate(text.replace("\r", "").split("\n")):
            if line_i:
                self._send_keycode(_KVK_RETURN)
                if delay:
                    time.sleep(delay)
            if delay:
                # Per-character pacing for apps that drop fast synthetic input.
                for ch in line:
                    self._send_text_chunk(ch)
                    if should_continue is not None and not should_continue():
                        return False
                    time.sleep(delay)
            else:
                # Quartz's limit counts UTF-16 units, not Python characters.
                # Split at character boundaries so an emoji is never bisected.
                chunks, chunk, units = [], "", 0
                for ch in line:
                    width = len(ch.encode("utf-16-le")) // 2
                    if units + width > _MAC_UNICODE_CHUNK:
                        chunks.append(chunk)
                        chunk, units = "", 0
                    chunk += ch
                    units += width
                if chunk:
                    chunks.append(chunk)
                for chunk in chunks:
                    self._send_text_chunk(chunk)
                    if should_continue is not None and not should_continue():
                        return False
        return True


# How many characters go into one SendInput array.
#
# A single SendInput call is atomic in the sense Windows documents: no other
# thread's events are interleaved into the array. MEASURED CAVEAT (see
# tools/injection_harness.py): that guarantee covers INSERTION into the input
# queue, not DELIVERY. A 1351-character message still takes seconds to drain,
# and every event is dispatched against the keyboard/focus state at the moment
# it is consumed — so sending the whole transcript in one giant call does NOT
# make it safe. Holding Alt part-way through such a call still destroyed 777 of
# 1351 characters, because the queued events became WM_SYSCHAR on arrival.
#
# So the chunk is deliberately SMALL. It bounds how much text is already
# committed to the queue and therefore beyond recall when the user touches a
# key, and it creates frequent points where the policy layer can re-check
# modifiers and focus before committing any more. Chunks split on CHARACTER
# boundaries, so a UTF-16 surrogate pair is never torn across two calls.
_WIN_ATOMIC_CHUNK_CHARS = 48

# Above this many characters, synthesized keystrokes are not a safe way to
# deliver a dictation and we hand the text over via the clipboard instead.
#
# This is not a tuning knob picked by feel — it follows from a measured
# property of SendInput. Injected events are QUEUED, and SendInput runs far
# ahead of the app consuming them, so by the time the user touches a key we
# have already committed text we cannot retract and cannot validate. Measured
# with tools/injection_harness.py on a 1351-character passage: holding Alt for
# half a second mid-delivery destroyed 777 characters with one giant atomic
# call and still 503 with small chunks plus between-chunk revalidation. There
# is no chunk size that fixes it, because the producer/consumer gap is the
# defect, not the call granularity.
#
# A clipboard paste has no such gap: the app pulls the whole string in one
# operation, so it is all-or-nothing by construction.
#
# This is ZERO, and the number is the fix, not a tuning knob.
#
# It was 100 until 2026-07-28, on the theory that short text is safe to type
# because the exposure window is only tens of milliseconds. That theory was
# wrong. A 48-character dictation — comfortably under the old threshold, so it
# was typed — arrived in Windows 11's Notepad as the first word followed by a
# run of identical dots. Typing is unsafe there at ANY length, because the
# failure is in how a WinUI/XAML app resolves the VK_PACKET events
# KEYEVENTF_UNICODE synthesizes, and that has nothing to do with how much text
# there is (see the module docstring).
#
# Any non-zero value re-creates the configuration that broke: keystroke mode
# with long_text_via_paste on meant SHORT text typed (corrupts in modern apps)
# and LONG text pasted (useless to the paste-refusing app that is the entire
# reason for choosing keystroke mode). It failed in both directions at once.
# At zero, the two remaining configurations each do one coherent thing:
#
#   long_text_via_paste=True  (default) -> everything is pasted
#   long_text_via_paste=False           -> everything is typed, literally
#
# NOT SHIPPED, and why: pacing the keystrokes instead (key_delay, which
# _type_paced already implements and nothing sets) is the other candidate fix,
# and it may well work — but the delay would have to be measured against real
# Windows 11 Notepad, and a value picked by feel is exactly the kind of
# reasoning that produced the 100 above. If someone measures one that comes out
# byte-exact at or under ~5 ms/char, it belongs here with the machine it was
# measured on; past that it is half a second of visible typing for a 100-char
# dictation and pasting is simply the better answer.
#
# WHERE NOT TO MEASURE IT: tools/injection_harness.py. Its receiver is a
# classic Win32 EDIT control, which resolves VK_PACKET correctly at any speed,
# so it reports a perfect run for text Notepad would turn into dots. It is the
# right tool for the held-modifier/focus-change defect and the wrong one for
# this. Use real Notepad; docs/manual-smoke-test.md has the procedure.
_KEYSTROKE_SAFE_CHARS = 0

# Seconds our text stays on the clipboard at least, whatever the user does.
_LEAST_LOAN = 0.2

# How often a paste starts over because a key went down, or another window came
# up, while another program was holding the clipboard. Then the words are typed.
_ROUNDS = 5


class _Win32Backend:
    """Windows backend built on ctypes (user32/kernel32/advapi32) + win32clipboard.

    Every capability is guarded independently: if one Win32 call is unavailable we
    degrade that single feature (e.g. skip the elevation check) rather than losing
    the whole backend.
    """

    available = True

    _INPUT_KEYBOARD = 1
    _KEYEVENTF_KEYUP = 0x0002
    _KEYEVENTF_UNICODE = 0x0004

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wintypes = wintypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        try:
            self._advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        except Exception:  # pragma: no cover
            self._advapi32 = None

        # GetAsyncKeyState returns SHORT; high bit set == key currently down.
        self._user32.GetAsyncKeyState.restype = ctypes.c_short
        self._user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
        self._user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self._user32.GetClassNameW.restype = ctypes.c_int
        self._user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD

        # Memory handles are as wide as a pointer; ctypes would cut them in half.
        for name, result, *args in (
                ("GlobalAlloc", wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t),
                ("GlobalLock", wintypes.LPVOID, wintypes.HGLOBAL),
                ("GlobalUnlock", wintypes.BOOL, wintypes.HGLOBAL),
                ("GlobalFree", wintypes.HGLOBAL, wintypes.HGLOBAL)):
            call = getattr(self._kernel32, name)
            call.restype, call.argtypes = result, args

        # So are process handles, and the one that means "this program" does not
        # survive the cut: Windows then refuses to say whether we run as
        # administrator, and every administrator window looks out of reach.
        self._kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32.OpenProcess.argtypes = [
            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        if self._advapi32 is not None:
            self._advapi32.OpenProcessToken.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
            self._advapi32.GetTokenInformation.argtypes = [
                wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD)]

        try:
            import win32clipboard
            self._clip = win32clipboard
        except Exception:  # pragma: no cover - pywin32 is in requirements
            self._clip = None

        self._we_elevated = None  # cached; None until first check

        self._build_input_structs()

    # -- SendInput plumbing -------------------------------------------------
    def _build_input_structs(self):
        ctypes = self._ctypes
        wintypes = self._wintypes

        ULONG_PTR = wintypes.WPARAM  # pointer-sized, correct on 32- and 64-bit

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", wintypes.DWORD),
                ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD),
            ]

        class _INPUTunion(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]

        self._KEYBDINPUT = KEYBDINPUT
        self._INPUT = INPUT
        self._user32.SendInput.argtypes = [
            wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT

    def _key_event(self, vk=0, scan=0, flags=0):
        inp = self._INPUT()
        inp.type = self._INPUT_KEYBOARD
        inp.ki = self._KEYBDINPUT(vk, scan, flags, 0, 0)
        return inp

    def _send(self, inputs):
        arr = (self._INPUT * len(inputs))(*inputs)
        n = self._user32.SendInput(len(inputs), arr, self._ctypes.sizeof(self._INPUT))
        if n != len(inputs):
            raise OSError("SendInput injected %d of %d events" % (n, len(inputs)))

    # -- window / focus -----------------------------------------------------
    def foreground_window(self):
        try:
            return self._user32.GetForegroundWindow()
        except Exception:
            return None

    def _class_name(self, hwnd):
        buf = self._ctypes.create_unicode_buffer(256)
        n = self._user32.GetClassNameW(hwnd, buf, 256)
        return buf.value if n else ""

    def is_no_target(self, hwnd):
        if not hwnd:
            return True
        try:
            return self._class_name(hwnd) in _NO_TARGET_CLASSES
        except Exception:
            return False

    def _pid_of_window(self, hwnd):
        pid = self._wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, self._ctypes.byref(pid))
        return pid.value

    def _token_is_elevated(self, hproc):
        """True/False, or None if it can't be determined."""
        if self._advapi32 is None:
            return None
        ctypes = self._ctypes
        wintypes = self._wintypes
        TOKEN_QUERY = 0x0008
        TokenElevation = 20
        hToken = wintypes.HANDLE()
        if not self._advapi32.OpenProcessToken(
                hproc, TOKEN_QUERY, ctypes.byref(hToken)):
            return None
        try:
            elevation = wintypes.DWORD()
            size = wintypes.DWORD()
            ok = self._advapi32.GetTokenInformation(
                hToken, TokenElevation, ctypes.byref(elevation),
                ctypes.sizeof(elevation), ctypes.byref(size))
            if not ok:
                return None
            return bool(elevation.value)
        finally:
            self._kernel32.CloseHandle(hToken)

    def _self_elevated(self):
        if self._advapi32 is None:
            return False
        try:
            hproc = self._kernel32.GetCurrentProcess()  # pseudo-handle
            elev = self._token_is_elevated(hproc)
            return bool(elev)
        except Exception:
            return False

    def is_blocked(self, hwnd):
        """True if UIPI would block us from injecting into hwnd.

        A non-elevated process cannot send input to a higher-integrity (elevated)
        window. If we can't even open the target process we treat it as blocked —
        that access failure is itself the UIPI signal.
        """
        if not hwnd:
            return False
        try:
            if self._we_elevated is None:
                self._we_elevated = self._self_elevated()
            if self._we_elevated:
                return False  # elevated: we can inject anywhere
            pid = self._pid_of_window(hwnd)
            if not pid:
                return False
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            hproc = self._kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not hproc:
                return True  # cannot open a higher-integrity process
            try:
                elev = self._token_is_elevated(hproc)
                return bool(elev)  # unknown -> don't over-block
            finally:
                self._kernel32.CloseHandle(hproc)
        except Exception:
            return False

    # -- modifiers ----------------------------------------------------------
    def modifiers_down(self):
        try:
            for vk in (VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN):
                if self._user32.GetAsyncKeyState(vk) & 0x8000:
                    return True
            return False
        except Exception:
            return False

    def right_button_down(self):
        """The button that opens the menu with "Paste" in it."""
        try:
            # Windows answers for the button on the right hand side, which is the
            # other one for somebody who has swapped them (SM_SWAPBUTTON).
            button = 0x01 if self._user32.GetSystemMetrics(23) else 0x02
            return bool(self._user32.GetAsyncKeyState(button) & 0x8000)
        except Exception:
            return False

    # -- clipboard ----------------------------------------------------------
    def clipboard_sequence(self):
        try:
            return self._user32.GetClipboardSequenceNumber()
        except Exception:
            return None

    def _open_clipboard(self, patience=1.0):
        """OpenClipboard, waiting a moment if another app is holding it.

        It used to be 60 ms. A program that held it for a tenth of a second cost
        the user what they had copied: the dictation stayed there instead.
        """
        if self._clip is None:
            return False
        deadline = time.monotonic() + patience
        while True:
            try:
                self._clip.OpenClipboard()
                return True
            except Exception:
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.01)

    def borrow_clipboard(self, text, ready):
        """Put ``text`` on the clipboard; return what was there before.

        All in one opening: a program that got in between saving and filling had
        its copy overwritten, and the older one was given back. ``ready()`` is
        asked when nobody can keep us waiting any more, because the user carries on
        meanwhile. If it says no, nothing is touched (:class:`_NotReady`).
        """
        if self._clip is None:
            raise RuntimeError("win32clipboard unavailable")
        if not self._open_clipboard():
            # Pasting without a backup could cost what was copied. Typing cannot.
            raise RuntimeError("another program is holding the clipboard")
        try:
            saved = self._read_all()
            if not ready():
                raise _NotReady
            try:
                self._write_text(text)
            except Exception:
                self._write_all(saved)
                raise
            return saved
        finally:
            self._clip.CloseClipboard()

    def backup_clipboard(self):
        if self._clip is None:
            return None
        if not self._open_clipboard():
            raise RuntimeError("another program is holding the clipboard")
        try:
            return self._read_all()
        finally:
            self._clip.CloseClipboard()

    def _read_all(self):
        """Everything on the (open) clipboard that can be read by value."""
        data, fmt = {}, 0
        while True:
            fmt = self._clip.EnumClipboardFormats(fmt)
            if not fmt:
                return data
            if fmt in _SKIP_CLIPBOARD_FORMATS:
                continue
            try:
                data[fmt] = self._clip.GetGlobalMemory(
                    self._clip.GetClipboardDataHandle(fmt))
            except Exception:
                pass  # some formats can't be read by value; skip them

    def _put(self, fmt, data):
        """Put one kind of data on the (open) clipboard, byte for byte.

        pywin32 would allocate the memory for us, but it first tries to read a
        number in what it is given and uses that as an address. A phone number,
        dictated or merely copied beforehand, killed the app without a word.
        """
        handle = self._kernel32.GlobalAlloc(0x0002, len(data))   # GMEM_MOVEABLE
        memory = handle and self._kernel32.GlobalLock(handle)
        if not memory:
            raise MemoryError("no memory for the clipboard")
        self._ctypes.memmove(memory, data, len(data))
        self._kernel32.GlobalUnlock(handle)
        try:
            self._clip.SetClipboardData(fmt, handle)     # Windows owns it from here
        except Exception:
            self._kernel32.GlobalFree(handle)
            raise

    def _keep_out_of_history(self):
        """Mark what is on the (open) clipboard as private. Windows then leaves
        it out of the clipboard history (Win+V) and does not send it to the
        user's other devices. Pasting works as always."""
        try:
            self._put(self._clip.RegisterClipboardFormat(
                "ExcludeClipboardContentFromMonitorProcessing"), b"1")
        except Exception:
            log.warning("could not keep the dictation out of the clipboard history")

    def restore_clipboard(self, snapshot):
        if snapshot is None or self._clip is None:
            return
        ours = self.clipboard_sequence()
        # More patient than when borrowing: several programs may hold it one after
        # the other, and giving up here would cost what was copied.
        if not self._open_clipboard(patience=5.0):
            log.warning("could not put back what was copied before the dictation: "
                        "another program is holding the clipboard")
            return
        try:
            if self.clipboard_sequence() != ours:
                log.info("something new was copied while we waited; it stays")
                return
            self._write_all(snapshot)
        finally:
            self._clip.CloseClipboard()

    def _write_all(self, snapshot):
        self._clip.EmptyClipboard()
        for fmt, val in snapshot.items():
            try:
                self._put(fmt, val)
            except Exception:
                pass  # best-effort per format
        if snapshot:
            self._keep_out_of_history()     # it is in there already

    def set_clipboard_text(self, text):
        if self._clip is None:
            raise RuntimeError("win32clipboard unavailable")
        if not self._open_clipboard():
            raise RuntimeError("could not open clipboard")
        try:
            self._write_text(text)
        finally:
            self._clip.CloseClipboard()

    def _write_text(self, text):
        self._clip.EmptyClipboard()
        self._put(CF_UNICODETEXT, (text + "\0").encode("utf-16-le", "surrogatepass"))
        self._keep_out_of_history()

    # -- input synthesis ----------------------------------------------------
    def send_paste(self):
        """Synthesize a clean Ctrl+V (physical modifiers already released)."""
        self._send([
            self._key_event(vk=VK_CONTROL),
            self._key_event(vk=VK_V),
            self._key_event(vk=VK_V, flags=self._KEYEVENTF_KEYUP),
            self._key_event(vk=VK_CONTROL, flags=self._KEYEVENTF_KEYUP),
        ])

    def _char_events(self, ch):
        """Every INPUT event one character needs, as an indivisible group.

        Returning per-character groups is what keeps a UTF-16 surrogate pair
        (two events each, four in total) inside a single SendInput call — split
        across two calls the target app can receive a lone surrogate and render
        the replacement glyph instead of the astral character.
        """
        if ch == "\r":
            return []
        if ch == "\n":
            # A synthesized newline has to be a real Return key: many apps
            # ignore a "typed" \n character.
            return [self._key_event(vk=VK_RETURN),
                    self._key_event(vk=VK_RETURN, flags=self._KEYEVENTF_KEYUP)]
        code = ord(ch)
        if code > 0xFFFF:  # astral plane -> UTF-16 surrogate pair
            code -= 0x10000
            units = (0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF))
        else:
            units = (code,)
        events = []
        for unit in units:
            events.append(self._key_event(
                scan=unit, flags=self._KEYEVENTF_UNICODE))
            events.append(self._key_event(
                scan=unit,
                flags=self._KEYEVENTF_UNICODE | self._KEYEVENTF_KEYUP))
        return events

    def type_unicode(self, text, delay=0.0, should_continue=None):
        """Type ``text``. Returns True if all of it was delivered.

        ``should_continue`` is an optional predicate consulted *between*
        SendInput calls. Returning False abandons the remainder — the caller
        then knows the delivery was partial and can say so, instead of leaving
        the user with half a sentence and no explanation.
        """
        if delay:
            # Explicit pacing is mutually exclusive with atomicity: the caller
            # has asked for gaps. Kept for apps that drop fast synthetic input;
            # nothing sets it by default.
            return self._type_paced(text, delay, should_continue)

        batch = []
        chars = 0
        first = True
        for ch in text:
            batch.extend(self._char_events(ch))
            chars += 1
            if chars >= _WIN_ATOMIC_CHUNK_CHARS:
                if not self._flush(batch, should_continue, first):
                    return False
                batch, chars, first = [], 0, False
        return self._flush(batch, should_continue, first)

    def _flush(self, events, should_continue, first):
        """Send one atomic array. Returns False if delivery was abandoned."""
        if not events:
            return True
        # The caller's guard already validated the target before the first
        # call; only re-validate when we were forced to break the message up.
        if not first and should_continue is not None and not should_continue():
            log.warning("target changed mid-injection; abandoning the remaining "
                        "text (it is preserved in history)")
            return False
        self._send(events)
        return True

    def _type_paced(self, text, delay, should_continue=None):
        for ch in text:
            events = self._char_events(ch)
            if events:
                self._send(events)
            if should_continue is not None and not should_continue():
                log.warning("target changed mid-injection; abandoning the "
                            "remaining text (it is preserved in history)")
                return False
            time.sleep(delay)
        return True


def _make_backend():
    if sys.platform == "win32":
        try:
            return _Win32Backend()
        except Exception as e:  # pragma: no cover
            log.warning("Win32 insertion backend unavailable (%s); "
                        "falling back to pyperclip/pynput", e)
    elif sys.platform == "darwin":
        try:
            return _MacBackend()
        except Exception as e:  # pragma: no cover
            log.warning("macOS insertion backend unavailable (%s); "
                        "falling back to pyperclip/pynput", e)
    return _NullBackend()


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------
class _WaitBudget:
    """Seconds one delivery may spend waiting for physical modifiers to lift.

    Shared by every between-chunk wait of a single insertion so they draw from
    one pool. Without it a chunked backend multiplies the timeout by the chunk
    count, and a user resting a finger on Alt could freeze a long delivery for
    minutes.
    """

    __slots__ = ("remaining",)

    def __init__(self, seconds):
        self.remaining = seconds

    def spend(self, seconds):
        self.remaining = max(0.0, self.remaining - seconds)


class TextInserter:
    """Insert transcribed text into the focused application.

    Parameters
    ----------
    mode:
        ``"paste"`` (clipboard, default) or ``"keystroke"`` (synthesized
        typing). Keystroke mode is not offered in Settings — it corrupts text
        in WinUI/XAML apps at any length (see the module docstring) — and is
        reached only by setting ``insertion_mode`` in config.json.
    restore_delay:
        Longest time in seconds that our text stays on the clipboard after
        Ctrl+V, for programs that read it late. What was there goes back earlier,
        though not before 0.2 s, when the user presses a modifier key or the
        right mouse button. A thread does that after :meth:`insert` has returned;
        with 0 it goes back at once, within :meth:`insert`. Restore is
        additionally gated on the clipboard sequence number so we never clobber
        newer content the user copied in the meantime.
    key_delay:
        Inter-key delay (seconds) for the keystroke path, routing it through
        :meth:`_type_paced`. Some apps drop very fast synthesized input; a
        small value (e.g. 0.003) makes typing more reliable. Still 0 by
        default and nothing in the app sets it: pacing is a plausible fix for
        the Notepad corruption, but shipping a delay picked by feel rather than
        measured against the real app is what produced the wrong threshold in
        the first place. See :data:`_KEYSTROKE_SAFE_CHARS`.
    modifier_timeout:
        Max seconds to wait for physical modifier keys to be released before
        sending the paste/typing. Prevents a held push-to-talk chord from turning
        Ctrl+V into an unintended shortcut.
    on_notice:
        Optional ``callable(str)`` invoked with a human-readable message when a
        dictation cannot be inserted (no target / elevated window / failure). The
        returned :class:`InsertResult` is the primary signal; this callback is a
        convenience so notices work before the history layer is wired.
    long_text_via_paste:
        In ``"keystroke"`` mode, deliver through the clipboard instead of
        typing, because synthesized keystrokes cannot deliver a dictation
        intact (``_KEYSTROKE_SAFE_CHARS`` is 0, so this covers all of it). Set
        False to force literal keystrokes at the documented cost. Backed by the
        config key of the same name — no longer a Settings row, because with
        the mode itself out of the UI it could never have changed anything a
        user saw. The real escape hatch for an app that ignores Ctrl+V is both
        keys set by hand; see the module docstring's table.
    backend:
        Injectable platform backend (for tests). Defaults to the platform backend.
    still_dictating:
        Callable -> bool: the user is talking again. The hotkey may be held for
        that, so the text waits for as long as it takes.
    """

    # What was copied before our last text is not back on the clipboard yet. For
    # all inserters together: saving the settings builds a new one.
    _on_loan = False

    def __init__(self, mode="paste", restore_delay=1.0, *, key_delay=0.0,
                 modifier_timeout=2.0, on_notice=None, backend=None,
                 long_text_via_paste=True, still_dictating=None):
        self.mode = mode
        self.long_text_via_paste = long_text_via_paste
        self.restore_delay = restore_delay
        self.key_delay = key_delay
        self.modifier_timeout = modifier_timeout
        self.on_notice = on_notice
        self.still_dictating = still_dictating or (lambda: False)
        self.backend = backend if backend is not None else _make_backend()

    # -- public -------------------------------------------------------------
    def capture_target(self):
        """Return the current foreground window handle (opaque).

        NOT used by the dictation flow, by product decision: the transcript is
        delivered to whatever is focused when dictation ENDS, so that speaking
        while alt-tabbing around and finishing on a different field puts the
        text in that field. Pinning the target to where dictation STARTED would
        break exactly that. :meth:`insert` therefore captures the target itself
        at call time, which still catches focus changes during the
        modifier-release wait.

        Kept as a public hook for callers that genuinely want start-pinned
        delivery (nothing in the app does today).
        """
        return self.backend.foreground_window()

    def insert(self, text: str, target=None) -> InsertResult:
        """Insert ``text``; return an :class:`InsertResult` describing the outcome.

        ``target`` — optional expected foreground window. Defaults to whatever
        is focused right now, which is what the product promises: the transcript
        goes wherever the cursor is when dictation ENDS, no matter which app the
        user wandered through while speaking.

        Deliberately two positional parameters and no required keyword: callers
        wrap this object (the scratchpad router delegates with a bare
        ``insert(text)``), and a required keyword here would break them.

        The text before this one may still be on the clipboard (see
        ``restore_delay``). That has to be over first, or it would be saved as
        what the user had copied.

        KNOWN TENSION, left as it was on purpose (2026-07-28). The default paste
        path below falls back to typing when the clipboard itself raises — a
        locked clipboard, a refused SendInput. That fallback predates the
        Notepad finding, and it now sits slightly against it: in a WinUI/XAML
        app the rescue attempt is what produces the dots, silently, on the
        DEFAULT path.

        It was not changed here because the trade genuinely cuts both ways. In
        the overwhelming majority of targets (classic Win32 controls, browsers,
        Electron) typing works and the fallback is the difference between the
        user getting their dictation and getting nothing. The alternative —
        returning FAILED and pointing at History — is more honest in Notepad
        and worse everywhere else. Deciding that is a product call about the
        default delivery path, not a bug fix, so it is written down here rather
        than made quietly. The path is rare: it takes a clipboard that another
        program holds for a whole second, keys or windows that change again and
        again while one does, or a send_paste that is refused.
        """
        if not text:
            return InsertResult.SKIPPED

        self.finish()
        expected = target if target is not None else self.backend.foreground_window()

        if self.mode == "keystroke":
            result = self._do_keystroke(text, expected)
        else:
            try:
                result = self._do_paste(text, expected)
            except Exception as e:
                log.warning("paste failed (%s); using keystroke fallback", e)
                try:
                    result = self._do_type(text, expected)
                except Exception as e2:
                    log.error("keystroke fallback also failed: %s", e2)
                    result = InsertResult.FAILED
        return self._notify(result)

    def finish(self, limit=6.5):
        """Wait until what was copied before the last text is back.

        That takes a second at most, or 6 if other programs are holding the
        clipboard. Also needed before the app ends, which would take the thread
        that gives it back along.
        """
        give_up = time.monotonic() + limit
        while TextInserter._on_loan and time.monotonic() < give_up:
            time.sleep(0.01)

    # -- internals ----------------------------------------------------------
    def _wait_for_modifiers(self, budget=None):
        """Block until physical modifiers are released, or the wait runs out.

        Returns True if they came up, False if the wait was cut short. Whether
        False is fatal is the caller's decision: :meth:`_guard` proceeds anyway
        (hold-to-talk means modifiers are legitimately down when a dictation
        ends, and refusing to deliver then would break the feature), while
        :meth:`_ready_for_next_chunk` aborts, because continuing there is what
        turns the rest of a message into WM_SYSCHAR.

        ``budget`` — optional :class:`_WaitBudget` shared across one delivery's
        many between-chunk waits, so they draw down a single pool instead of
        each getting a fresh ``modifier_timeout``.
        """
        limit = self.modifier_timeout
        if budget is not None:
            limit = min(limit, budget.remaining)
        started = time.monotonic()
        deadline = started + limit
        released = True
        while self.backend.modifiers_down():
            if self.still_dictating():
                deadline = time.monotonic() + limit
            elif time.monotonic() >= deadline:
                log.warning("modifiers still held after %.2fs of waiting", limit)
                released = False
                break
            time.sleep(0.01)
        if budget is not None:
            budget.spend(time.monotonic() - started)
        return released

    def _guard(self, expected):
        """Return ``(abort, released)``: an InsertResult to abort with, or None to
        proceed, and whether the modifier keys came up.

        Runs the modifier-release wait first (focus can change during it), then
        re-reads the foreground window and checks the no-target / focus-change /
        elevation conditions against that fresh value.
        """
        permission = getattr(self.backend, "insertion_permission", None)
        if permission is not None and permission() is False:
            return InsertResult.PERMISSION_DENIED, True
        released = self._wait_for_modifiers()
        return self._refusal(expected), released

    def _refusal(self, expected):
        """Why the window in front must not get the text, or None if it may."""
        hwnd = self.backend.foreground_window()
        if self.backend.is_no_target(hwnd):
            return InsertResult.NO_TARGET
        if expected is not None and hwnd is not None and hwnd != expected:
            log.info("foreground window changed before insert; aborting")
            return InsertResult.NO_TARGET
        if self.backend.is_blocked(hwnd):
            return InsertResult.BLOCKED
        return None

    def _still_ready(self, expected, released):
        """Is everything as _guard left it? Asked while we have the clipboard.

        A key that _guard waited for in vain does not count. A finger resting on
        Shift, or a Win key that Windows wrongly believes is held, must not keep
        the words back. Unless the user is talking again: that is the hotkey.
        """
        if ((released or self.still_dictating())
                and self.backend.modifiers_down()):
            return False
        return self._refusal(expected) is None

    def _do_keystroke(self, text, expected):
        """Keystroke mode, but not at the cost of delivering a broken message.

        With ``long_text_via_paste`` on — the default — this delivers via the
        clipboard, because :data:`_KEYSTROKE_SAFE_CHARS` is 0: synthesized
        keystrokes cannot be trusted to deliver a dictation intact at any
        length (long ones lose characters to the SendInput producer/consumer
        gap, short ones come out as dots in WinUI/XAML apps). If the clipboard
        or SendInput calls RAISE we fall straight back to typing.

        Turning ``long_text_via_paste`` off is what actually asks for literal
        typing, and it now means literal typing for everything rather than only
        below a threshold. That is the setting for an app which silently
        ignores Ctrl+V: such an app raises nothing and cannot be detected (see
        the module docstring), so the fallback above will never rescue it and
        the user has to say up front that pasting is not an option for them.
        """
        if self.long_text_via_paste and len(text) > _KEYSTROKE_SAFE_CHARS:
            log.info("keystroke mode: delivering %d chars via the clipboard, "
                     "because synthesized typing corrupts text in modern "
                     "Windows apps; set long_text_via_paste=False to force "
                     "literal typing", len(text))
            try:
                return self._do_paste(text, expected)
            except Exception as e:
                log.warning("clipboard delivery of a dictation failed (%s); "
                            "falling back to synthesized keystrokes", e)
        return self._do_type(text, expected)

    def _do_paste(self, text, expected):
        """Deliver via the clipboard. PASTED means "Ctrl+V was sent", no more.

        There is no sound way to confirm the target acted on the paste — see
        "Whether a paste actually landed cannot be verified" in the module
        docstring for the options considered and why each is unsound. We do not
        substitute a heuristic for a guarantee we do not have; keystroke mode
        and ``long_text_via_paste=False`` are the honest answers for apps that
        refuse Ctrl+V.
        """
        b = self.backend
        for _ in range(_ROUNDS):
            # All the waiting for keys happens here, with nothing of ours on the
            # clipboard: the user may be holding Ctrl to paste their own copy.
            abort, released = self._guard(expected)
            if abort is not None:
                return abort
            try:
                saved = b.borrow_clipboard(
                    text, lambda: self._still_ready(expected, released))
                break
            except _NotReady:
                log.info("something changed just before the paste; looking again")
        else:
            raise RuntimeError("keys or windows kept changing")
        # We borrow the clipboard; we give it back. Also when send_paste raises
        # (SendInput can, e.g. UIPI or a stuck low-level hook): the caller falls
        # back to typing, and nobody would ever notice that the user's clipboard
        # was left holding their transcript.
        seq_ours = None
        try:
            seq_ours = b.clipboard_sequence()
            b.send_paste()
        except Exception:
            self._give_back(saved, seq_ours)
            raise
        if self.restore_delay <= 0:
            self._give_back(saved, seq_ours)
            return InsertResult.PASTED
        TextInserter._on_loan = True
        try:
            threading.Thread(target=self._give_back_later, args=(saved, seq_ours),
                             daemon=True).start()
        except RuntimeError:        # no thread to be had: then the caller waits
            self._give_back_later(saved, seq_ours)
        return InsertResult.PASTED

    def _give_back_later(self, saved, seq_ours):
        """Leave our text to a program that reads it late, then give back what was
        there: after ``restore_delay``, or as soon as the user may be about to
        paste that themselves, with the keyboard or from the right-click menu."""
        b, sent, clicked = self.backend, time.monotonic(), False
        try:
            while (waited := time.monotonic() - sent) < self.restore_delay:
                # The menu stays open after the click. A key is another matter: right
                # after the paste, our own Ctrl may still read as down.
                clicked = clicked or b.right_button_down()
                if waited >= _LEAST_LOAN and (clicked or b.modifiers_down()):
                    break
                time.sleep(0.01)
        finally:
            self._give_back(saved, seq_ours)
            TextInserter._on_loan = False

    def _give_back(self, saved, seq_ours):
        # Guarded: a failure to give the clipboard back must not replace the
        # exception that got us here, which is the one the caller needs in order
        # to fall back to typing.
        try:
            # Only restore if the clipboard still holds our text. If the
            # sequence number advanced, something else wrote the clipboard
            # after us and restoring the old backup would clobber it.
            seq_now = self.backend.clipboard_sequence()
            if seq_ours is None or seq_now is None or seq_now == seq_ours:
                self.backend.restore_clipboard(saved)
            else:
                log.info("clipboard changed after paste; skipping restore to avoid clobber")
        except Exception:
            log.exception("restoring the borrowed clipboard failed")

    def _ready_for_next_chunk(self, expected, budget=None):
        """Gate between two SendInput calls: safe to commit more text?

        Returns ``(ok, reason)`` — ``reason`` is the :class:`InsertResult` the
        delivery should end with when ``ok`` is False.

        This is where the keystroke path actually earns its reliability. Sending
        one huge atomic array does not help (the queue drains against live
        keyboard state), so instead we commit little and often, and before each
        further commitment:

          * wait for physical modifiers to be released — the user re-pressing
            the dictation hotkey mid-insert is what turned the rest of the
            message into WM_SYSCHAR and dropped it. If they come up in time the
            message resumes intact; if the wait runs out we STOP rather than
            send the rest into a modified keyboard state and corrupt it again.
          * confirm the foreground window is still the one we validated. If the
            user switched apps, we stop rather than spray the tail into
            whatever they opened.

        Either way the caller reports an undelivered outcome, so the user is
        told the message stopped rather than left to notice half a sentence.
        History has the whole transcript.
        """
        if not self._wait_for_modifiers(budget):
            return False, InsertResult.INTERRUPTED
        hwnd = self.backend.foreground_window()
        if self.backend.is_no_target(hwnd):
            return False, InsertResult.NO_TARGET
        if expected is not None and hwnd is not None and hwnd != expected:
            return False, InsertResult.NO_TARGET
        return True, None

    def _do_type(self, text, expected):
        abort, _ = self._guard(expected)
        if abort is not None:
            return abort
        # ONE pool of waiting time for the whole delivery. Backends chunk (48
        # chars per SendInput on Windows, 20 UTF-16 units per Quartz post on
        # macOS), so a per-wait timeout would let a held modifier stall a long
        # transcript for modifier_timeout x chunk-count — minutes of a frozen
        # half-typed sentence. The pool counts time SPENT WAITING, not wall
        # clock, so a long but unobstructed delivery never exhausts it.
        budget = _WaitBudget(self.modifier_timeout)
        stopped_by = []

        def ready():
            ok, reason = self._ready_for_next_chunk(expected, budget)
            if not ok:
                stopped_by.append(reason)
            return ok

        try:
            complete = self.backend.type_unicode(
                text, self.key_delay, should_continue=ready)
        except Exception as e:
            # SendInput refusing the array (UIPI, a stuck low-level hook) used
            # to escape insert() entirely; report it as an outcome so the user
            # gets told and the transcript is findable on the dashboard.
            log.error("keystroke injection failed: %s", e)
            return InsertResult.FAILED
        if complete is False:
            # Delivery stopped early. Whatever already landed stays, but the
            # user is told rather than left with a truncated sentence and no
            # explanation; History has the whole thing.
            log.warning("keystroke delivery stopped early (%s); the full text is "
                        "preserved", stopped_by[0] if stopped_by else "no target")
            return stopped_by[0] if stopped_by else InsertResult.NO_TARGET
        return InsertResult.TYPED

    def _notify(self, result):
        if self.on_notice is None:
            return result
        if result in _UNDELIVERED:
            try:
                self.on_notice(undelivered_message(result))
            except Exception:
                pass
        return result
