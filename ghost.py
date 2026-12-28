"""The ghost Command key: what does macOS believe about the modifier keys after a Cmd+V sent the way Rekounts sends it? Only macOS and TextEdit, no Rekounts. Throwaway check."""
import lost2
from busy import *

Q = Quartz; TABLES = {"HID": Q.kCGEventSourceStateHIDSystemState, "session": Q.kCGEventSourceStateCombinedSessionState}; C = Q.kCGEventFlagMaskCommand
KEYS = {"Command": (55, 0x100008, 0x08), "Control": (59, 0x40001, 0x01), "Shift": (56, 0x20002, 0x02), "Option": (58, 0x80020, 0x04)}          # code, flags, bit on a USB keyboard


def now(code=55):
    """For both of macOS's tables: the counter of modifier events, is this key held, the flags."""
    return {n: (Q.CGEventSourceCounterForEventType(t, Q.kCGEventFlagsChanged), bool(Q.CGEventSourceKeyState(t, code)), hex(Q.CGEventSourceFlagsState(t))) for n, t in TABLES.items()}


def like_rekounts(source=None, tap=Q.kCGHIDEventTap, up=C, release=False):
    for code, down, flags in ((9, True, C), (9, False, up)) + (((55, False, 0),) if release else ()):
        e = Q.CGEventCreateKeyboardEvent(source, code, down); Q.CGEventSetFlags(e, flags); Q.CGEventPost(tap, e)


class Board:
    """The software keyboard, see vkbd.py."""
    def __init__(self):
        self.p = subprocess.Popen(["sudo", sys.executable, "vkbd.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1); self.answer = self.p.stdout.readline().strip(); self.ok = self.answer == "ready"
        say("a keyboard on the driver's level:", self.answer if self.ok else self.answer + " " + self.p.stdout.read()[-600:]); time.sleep(3); sh("pkill -f KeyboardSetupAssistant", show=False)
    def send(self, mods, code=0): self.p.stdin.write(f"{mods} {code}\n"); self.p.stdin.flush(); return self.p.stdout.readline().strip()


def watch_keys(): subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1.5); say(watcher())


def question_1():
    """Does the counter stay the same across a Cmd+V sent the way Rekounts sends it?"""
    open_doc("q1"); lone(CTRL); time.sleep(0.4); say("before:", now()); moved = {n: [] for n in TABLES}
    for n in range(10):
        a = now(); like_rekounts(); time.sleep(0.15); b = now(); time.sleep(0.5); c = now()
        for t in TABLES: moved[t].append((b[t][0] - a[t][0], c[t][0] - a[t][0]))
    say("after:", now(), "| TextEdit:", (textedit_text() or "").count("old clipboard"), "pastes arrived")
    for t in TABLES: check(f"1. ten times Cmd+V like Rekounts: the {t} counter stays the same", all(m == (0, 0) for m in moved[t]), moved[t])


def press_all(way, press, release):
    """After a ghost Command: a real press and release of each modifier key."""
    for name, (code, flags, bit) in KEYS.items():
        like_rekounts(); time.sleep(0.3); a, n = now(), len(watcher()); r1 = press(code, flags, bit); time.sleep(0.15); b, own = now(), now(code); r2 = release(code, flags, bit); time.sleep(0.15); c = now(); end = now(code)
        say(f"{way}, {name}: codes {r1} {r2} | events {[re.sub(r' from_pid.*', '', x) for x in watcher()[n:]]}")
        for t in TABLES:
            say(f"     {t:8} counter {a[t][0]} -> {b[t][0]} -> {c[t][0]} | key 55 held: ghost {a[t][1]}, {name} down {b[t][1]}, after release {c[t][1]} | {name} itself held: {own[t][1]}, after release {end[t][1]} | flags {a[t][2]} {b[t][2]} {c[t][2]}")
            check(f"2. {way}: {name} moves the {t} counter, down and up", b[t][0] > a[t][0] and c[t][0] > b[t][0], f"{a[t][0]} {b[t][0]} {c[t][0]}"); check(f"3. {way}: after {name}, macOS no longer believes Command is held ({t})", not c[t][1], c[t])
            check(f"   {way}: while {name} is down, macOS says so ({t})", own[t][1], own[t])


def posted(): open_doc("posted"); press_all("sent by a program", lambda c, f, b: key(c, True, f), lambda c, f, b: key(c, False, 0))
def driver(): open_doc("driver"); press_all("driver's side", lambda c, f, b: lost2.driver_flags(c, f), lambda c, f, b: lost2.driver_flags(c, 0))


def keyboard():
    """The same with a keyboard that macOS takes for a real one, and then ordinary typing after a paste."""
    open_doc("keyboard"); b = Board(); shot("keyboard")
    if not check("a software keyboard is possible on this machine", b.ok, b.answer): return
    b.send(0, 0x04); b.send(0); time.sleep(0.5); say("typed one a:", repr(textedit_text()))
    press_all("software keyboard", lambda c, f, bit: b.send(bit), lambda c, f, bit: b.send(0))
    open_doc("typing"); lone(CTRL); like_rekounts(); time.sleep(0.4); g = now(); b.send(0, 0x04); time.sleep(0.05); b.send(0); time.sleep(0.4); say("after the ghost, one a typed:", repr(textedit_text()), "| before it", g, "| after it", now()); text = textedit_text() or ""
    check("typing a letter right after a paste gives that letter, not Command+letter", text == "old clipboard typinga", repr(text))
    like_rekounts(); time.sleep(0.3); b.send(0x08); time.sleep(0.06); b.send(0x08, 0x19); time.sleep(0.05); b.send(0x08); time.sleep(0.04); b.send(0); time.sleep(0.6); say("after another ghost, a real Command+V:", repr(textedit_text()), now()); b.p.stdin.close()


def other_ways():
    """Which way of sending Cmd+V leaves no ghost at all?"""
    private = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate); hid, session, last = Q.kCGHIDEventTap, Q.kCGSessionEventTap, Q.kCGAnnotatedSessionEventTap
    for i, (name, how) in enumerate({"as today": {}, "V up without the Command flag": {"up": 0}, "private source": {"source": private}, "private source, V up without the flag": {"source": private, "up": 0}, "session level": {"tap": session}, "last level": {"tap": last}, "with a Command release at the end": {"release": True}}.items()):
        open_doc(f"way-{i}"); lone(CTRL); time.sleep(0.4); a = now(); like_rekounts(**how); time.sleep(0.15); b = now(); time.sleep(1.0); c = now(); arrived = "old clipboard" in (textedit_text() or "")
        say(f"{name}: arrived {arrived} | ghost Command (HID, session): {c['HID'][1]}, {c['session'][1]} | after 0.15 s: {b} | after 1.2 s: {c} | before: {a}")
    lone(CTRL)


for s in (watch_keys, question_1, posted, driver, other_ways, keyboard): step(s)
finish()
