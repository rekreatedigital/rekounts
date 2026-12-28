"""One suite for every version. Throwaway check.

paste: a text program that reacts late, the person's own Cmd+V right after a dictation, two dictations in a row, quitting at once, a busy Mac
quiet: App Nap as on a normal Mac (lock and unlock, a minute of doing nothing without the pill), the lock screen, quitting while the speech engine calculates
"""
import signal
import lost, lost2, behind, busy
from final import still_allowed
from busy import *

PART = sys.argv[1]; END = T0 + float(sys.argv[2]) * 60
load = []


def talk(secs=3.0): hotkey_down(); time.sleep(0.5); subprocess.run(["afplay", "-t", str(secs), str(CLIP)]); time.sleep(0.2); hotkey_up(); return time.time()


def words_come(t, times=1, limit=90):
    """Wait until the dictated words are in the letter; how long did it take?"""
    while time.time() - t < limit:
        if words(textedit_text()).count("fellow") >= times: return time.time() - t
        if "old clipboard" in (textedit_text() or ""): return None
        time.sleep(0.03)
    return None


def board(): return sh(["pbpaste"], show=False)[1]


def watch_keys(): subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1); say(watcher())


# --- paste -----------------------------------------------------------------------------------------
def late_program():
    """The program with the text field is busy when Cmd+V comes and reads the clipboard only later."""
    for late in (0.0, 0.3, 0.6, 0.9):
        name = f"late-{late}"; open_doc(name); out = OUT / f"{name}-page.txt"; p = subprocess.Popen([sys.executable, "slow_app.py", str(late), str(out)]); time.sleep(3); who = front()
        t = talk()
        while time.time() - t < 60 and not (out.exists() and out.read_text()): time.sleep(0.05)
        time.sleep(1.6); text = out.read_text() if out.exists() else ""; shot(name); p.kill(); p.wait(); kind = "the words" if "fellow" in words(text) else "THE OLD CLIPBOARD" if "old clipboard" in text else "nothing" if not text else "something else"
        say(f"{name}: in front {who} | arrived: {kind} | {text!r}"); check(f"a program reads the clipboard {late} s late: the words arrive", kind == "the words", kind); check(f"a program reads the clipboard {late} s late: the old clipboard is back", board() == f"old clipboard {name}", repr(board()))


def own_paste():
    for wait in (0.3, 0.5, 0.8):
        name = f"own-{wait}"; open_doc(name); old = f"old clipboard {name}"; took = words_come(talk()); time.sleep(wait); shortcut(KEY_V); time.sleep(2.5); text = textedit_text() or ""
        check(f"own Cmd+V {wait} s after the words: the person gets what they had copied, once", took is not None and text.count(old) == 1 and words(text).count("fellow") == 1 and board() == old, f"{text!r}, clipboard {board()!r}")


def two_in_a_row():
    open_doc("two"); old = "old clipboard two"; first = words_come(talk()); second = words_come(talk(), 2); time.sleep(2); text = textedit_text() or ""
    check("two dictations directly after each other: both arrive, nothing else", first and second and old not in text and words(text).count("fellow") == 2, repr(text)); check("two dictations: the old clipboard is back", board() == old, repr(board()))


def two_waiting():
    """The second dictation is finished before the first one is pasted."""
    open_doc("waiting"); at = log_size(); first = talk(5.0); time.sleep(0.15); t = talk(1.6); early = textedit_text(); took = words_come(t, 2, 60); time.sleep(2); text, log = textedit_text() or "", log_from(at)
    say("in the letter when the second one ended:", repr(early), "| both there after", took); trace(log); held_up = re.findall(r"modifiers still held.*", log)
    check("a second dictation ends while the first is still being written: both arrive", took is not None and "old clipboard" not in text, repr(text)); check("the second one does not wait for a Command key nobody holds", not held_up, held_up); check("two waiting dictations: the old clipboard is back", board() == "old clipboard waiting", repr(board()))


def stuck_command():
    """Which way of sending Cmd+V leaves macOS believing that Command is still held? No Rekounts here, only macOS and TextEdit."""
    quit_app(); Q = Quartz; private = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate); TAPS = {"hid": Q.kCGHIDEventTap, "session": Q.kCGSessionEventTap, "annotated": Q.kCGAnnotatedSessionEventTap}
    C = Q.kCGEventFlagMaskCommand          # what Rekounts sends: Command, but neither the left nor the right key
    def send(source, tap, up_flags, release):
        for code, down, flags in ((9, True, C), (9, False, up_flags)) + (((CMD, False, 0),) if release else ()):
            e = Q.CGEventCreateKeyboardEvent(source, code, down); Q.CGEventSetFlags(e, flags); Q.CGEventPost(TAPS[tap], e)
    for i, (name, how) in enumerate({"as today": (None, "hid", C, False), "V up without the Command flag": (None, "hid", 0, False), "private source": (private, "hid", C, False), "private source, V up without the flag": (private, "hid", 0, False), "session level": (None, "session", C, False), "last level": (None, "annotated", C, False), "with a Command release at the end": (None, "hid", C, True)}.items()):
        open_doc(f"stuck-{i}"); lone(CTRL); time.sleep(0.4); before = held(); n = len(watcher()); send(*how); time.sleep(0.15); soon = held(); time.sleep(1.2); later = held()
        say(f"{name}: arrived {'old clipboard' in (textedit_text() or '')} | Command held before {before[1]}, after 0.15 s {soon[1]}, after 1.4 s {later[1]} | flags {Quartz.CGEventSourceFlagsState(HID):#x} | events: {[re.sub(r' from_pid.*', '', x) for x in watcher()[n:]]}")
    lone(CTRL); fresh("after-stuck")


def quit_at_once():
    open_doc("quit"); old = "old clipboard quit"; took = words_come(talk()); quit_app(); time.sleep(0.5); check("quitting right after the words: the old clipboard is back", took is not None and board() == old and not pid_of("Rekounts"), f"clipboard {board()!r}, letter {textedit_text()!r}"); fresh("again")


def how_late_is_textedit():
    how_late("idle Mac: when does TextEdit read the clipboard?", 20)


def busy_mac(times=20):
    """All processors at work. First how late TextEdit reads the clipboard, then real dictations."""
    load.extend(subprocess.Popen(["/bin/sh", "-c", "while :; do :; done"]) for _ in range(os.cpu_count())); time.sleep(3); sh("uptime"); kinds = []
    try:
        how_late(f"busy Mac, {len(load)} endless loops on {os.cpu_count()} processors: when does TextEdit read the clipboard?", 30)
        for n in range(times):
            if time.time() > END: say("time is up after", n); break
            open_doc(f"busy-{n + 1}"); kinds.append(speak(f"busy-{n + 1}", 2.2, limit=60))
        shot("busy"); check(f"busy Mac, {len(kinds)} dictations: the words arrive every time", kinds and all(k == "the words" for k in kinds), {k: kinds.count(k) for k in set(kinds)})
    finally: [p.kill() for p in load]


# --- quiet -----------------------------------------------------------------------------------------
def reaction(at, pressed):
    """How long after the key press did Rekounts notice it, by its own log?"""
    m = re.search(r"^(\S+ \S+),(\d+) DEBUG \S+ combo: down", log_from(at), re.M)
    return None if not m else round(time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) + int(m.group(2)) / 1000 - pressed, 2)


def one_after(name, what):
    at, pressed = log_size(), time.time(); kind = speak(name); say(f"Rekounts noticed the keys {reaction(at, pressed)} s after the press"); check(what, kind == "the words", kind); shot(name)


def napping(name):
    """Is macOS slowing a program down? The line stays empty when it is not."""
    pid = pid_of(name); return "not running" if not pid else re.sub(r"\s+", " ", sh(f"sudo taskinfo {pid} 2>/dev/null | grep -i 'suppression'; ps -o pri=,time= -p {pid}", show=False)[1])


def control_program(): sh("killall TextEdit", show=False); sh("open -gj -a Calculator"); time.sleep(1); say("App Nap control, a hidden Calculator:", napping("Calculator"))          # started after App Nap was allowed


def nap_and_lock():
    fresh("nap"); pid = pid_of("Rekounts"); open_doc("nap-lock"); look_at(pid, "nap-before"); press_the_lock_keys(); time.sleep(0.05); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); time.sleep(1); say("locked:", locked()); watch(pid, 70, "locked", 10); say("behind the lock: Rekounts", napping("Rekounts"), "| Calculator", napping("Calculator"), "| TextEdit", napping("TextEdit"))
    lost.LOCKS = check("App Nap on: the Mac can be unlocked again", locked() and unlock())
    if lost.LOCKS: say("the same process:", pid_of("Rekounts") == pid, "|", cpu(pid)); one_after("nap-lock", "App Nap on: the dictation right after unlocking arrives")


def nap_and_idle():
    quit_app(); set_config(show_pill=False); fresh("idle"); pid = pid_of("Rekounts"); open_doc("nap-idle"); time.sleep(65); say("after a minute of doing nothing:", cpu(pid)); say("Rekounts", napping("Rekounts"), "| Calculator", napping("Calculator")); one_after("nap-idle", "App Nap on, no pill, a minute of nothing: the dictation arrives")
    quit_app(); set_config(show_pill=True)


def lock_screen():
    """Nothing may be recorded or kept from the lock screen."""
    if not lost.LOCKS: return
    fresh("lock-screen"); before, at = entries(), log_size(); press_the_lock_keys(); time.sleep(0.05); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); time.sleep(4); say("locked:", locked())
    n = log_size(); hotkey_down(); time.sleep(0.5); subprocess.run(["afplay", "-t", "4", str(CLIP)]); hotkey_up(); time.sleep(14); held_there = "HOLD_PENDING" in log_from(n); shot("lock-screen"); unlock(); new = entries()[len(before):]
    check("the hotkey does not record on the lock screen", not held_there and not new, f"recorded: {held_there}, History {new}")
    before = entries(); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.5); press_the_lock_keys(); time.sleep(1.2); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); p.wait(); time.sleep(8); unlock(); new = entries()[len(before):]
    check("talking while locking: nothing is kept", not new, f"History {new}"); say("the letter:", repr(textedit_text()))


def many_locks(times=8):
    """Talk while locking, again and again. When the log goes quiet: is the process gone, stuck or asleep?"""
    if not lost.LOCKS: return
    fresh("many-locks"); took = []
    for n in range(times):
        if time.time() > END: break
        pid, at = pid_of("Rekounts"), log_size(); p = subprocess.Popen(["afplay", "-t", "4", str(CLIP)]); time.sleep(0.5); press_the_lock_keys(); time.sleep(1.2); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); t = time.time()
        while time.time() - t < 25 and "dictation timing" not in log_from(at): time.sleep(0.2)
        done = "dictation timing" in log_from(at); took.append(round(time.time() - t, 1) if done else "STALLED")
        if not done: say("STALLED. The process:", pid, "now", pid_of("Rekounts"), "|", cpu(pid)); trace(log_from(at)); look_at(pid, f"stalled-{n + 1}"); time.sleep(5); say("5 s later:", cpu(pid), "|", repr(log_from(at)[-300:]))
        p.wait(); unlocked = unlock()
        if not done: time.sleep(5); say("after unlocking:", unlocked, cpu(pid), "|", repr(log_from(at)[-400:])); look_at(pid, f"stalled-{n + 1}-unlocked")
    check(f"{len(took)} locks while talking: the transcription always ends behind the lock", took and "STALLED" not in took, took)


def quits(times=8):
    """Quit 0.5 to 4 seconds after the start, while the speech engine still warms up. 0 = normal, -11 = crash."""
    quit_app(); codes = []
    for n in range(times):
        if time.time() > END: break
        at = log_size(); p = subprocess.Popen([f"{APP}/Contents/MacOS/Rekounts"], env={**os.environ, "REKOUNTS_LOG_LEVEL": "DEBUG"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); t = time.time()
        while time.time() - t < 60 and "Rekounts started" not in log_from(at): time.sleep(0.1)
        time.sleep(0.5 + 0.5 * n); a = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(p.pid); a and a.terminate(); q = time.time()
        try: codes.append(p.wait(25))
        except subprocess.TimeoutExpired: codes.append("still there after 25 s"); p.kill()
        say(f"try {n + 1}: ended with {codes[-1]} after {time.time() - q:.1f} s")
    check("quitting right after the start never crashes", codes and all(c == 0 for c in codes), codes)


if __name__ == "__main__":
    steps = {"paste": (machine, microphone, prepare, ready, late_program, own_paste, stuck_command, two_in_a_row, two_waiting, quit_at_once), "busy": (watch_keys, how_late_is_textedit, busy_mac),
             "quiet": (watch_keys, nap_on, control_program, nap_and_lock, nap_and_idle, lock_screen, quits, still_allowed, many_locks)}[PART]
    for s in steps:
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
