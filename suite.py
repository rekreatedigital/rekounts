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


def own_paste(cases=((0.3, 0.06), (0.5, 0.06), (0.8, 0.06), (0.5, 0.025))):
    """The person pastes what they had copied, soon after a dictation. gap = between pressing Command and pressing V."""
    for wait, gap in cases:
        name = f"own-{wait}-{gap}"; open_doc(name); old = f"old clipboard {name}"; took = words_come(talk()); time.sleep(wait)
        key(CMD, True, F_CMD); time.sleep(gap); key(KEY_V, True, F_CMD); time.sleep(0.05); key(KEY_V, False, F_CMD); time.sleep(0.04); key(CMD, False, 0); time.sleep(2.5); text = textedit_text() or ""
        check(f"own Cmd+V {wait} s after the words, V {gap * 1000:.0f} ms after Command: the person gets what they had copied, once", took is not None and text.count(old) == 1 and words(text).count("fellow") == 1 and board() == old, f"{text!r}, clipboard {board()!r}")


def own_copy():
    """The person copies something new soon after a dictation. It must stay."""
    for wait in (0.3, 0.7):
        name = f"copy-{wait}"; open_doc(name); took = words_come(talk()); time.sleep(wait); shortcut(0); time.sleep(0.05); shortcut(8); time.sleep(2.5); text = textedit_text() or ""          # Cmd+A, Cmd+C
        check(f"something new copied {wait} s after the words stays on the clipboard", took is not None and "fellow" in words(text) and board() == text.strip(), f"letter {text!r}, clipboard {board()!r}")


def quick_board(): return str(AppKit.NSPasteboard.generalPasteboard().stringForType_("public.utf8-plain-text"))          # faster than pbpaste


def held_back(cases=(0.3, 0.6, 0.9)):
    """The same as late_program, but with TextEdit: Cmd+V reaches it only later."""
    for late in cases: open_doc(f"held-{late}"); kind = speak(f"held-{late}", late=late); check(f"Cmd+V reaches TextEdit {late} s late: the words arrive", kind == "the words", kind)


def loan():
    """Nobody touches anything: when is the old clipboard back?"""
    open_doc("loan"); took = words_come(talk()); t = time.time()
    while time.time() - t < 8 and quick_board() != "old clipboard loan": time.sleep(0.01)
    check("nobody touches anything: the old clipboard comes back by itself", quick_board() == "old clipboard loan", f"{time.time() - t:.2f} s after the words were there")


def own_menu():
    """The person pastes what they had copied with the right mouse button."""
    open_doc("menu"); old = "old clipboard menu"; took = words_come(talk()); time.sleep(0.35); before = quick_board()
    area = next(e for w in attr(app_element("TextEdit"), "AXWindows") for _, e, _ in tree(w) if attr(e, "AXRole") == "AXTextArea"); _, p = AX.AXValueGetValue(attr(area, "AXPosition"), AX.kAXValueCGPointType, None); _, z = AX.AXValueGetValue(attr(area, "AXSize"), AX.kAXValueCGSizeType, None)
    for kind in (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp): Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, Quartz.CGPointMake(p.x + z.width / 2, p.y + min(z.height * 0.7, 250)), Quartz.kCGMouseButtonRight)); time.sleep(0.08)
    time.sleep(0.1); after = quick_board(); say(f"clipboard before the right click {before!r}, 0.2 s after it {after!r}"); check("right click after a dictation: the old clipboard is back at once", after == old, repr(after)); time.sleep(0.3); shot("menu-open")
    for code in (35, 0, 1): stroke(code)          # p, a, s: the line "Paste" of the menu
    stroke(36); t = time.time()
    while time.time() - t < 12 and old not in (textedit_text() or ""): time.sleep(0.1)          # the first menu of TextEdit takes its time
    time.sleep(0.8); text = textedit_text() or ""; check("Paste from the right-click menu gives what the person had copied, once", text.count(old) == 1 and words(text).count("fellow") == 1, repr(text)); shot("menu-after")


def two_in_a_row():
    open_doc("two"); old = "old clipboard two"; first = words_come(talk()); second = words_come(talk(), 2); time.sleep(2); text = textedit_text() or ""
    check("two dictations directly after each other: both arrive, nothing else", first and second and old not in text and words(text).count("fellow") == 2, repr(text)); check("two dictations: the old clipboard is back", board() == old, repr(board()))


def two_waiting(n=1):
    """The second dictation is finished before the first one is pasted."""
    open_doc(f"waiting-{n}"); at = log_size(); first = talk(5.0); time.sleep(0.15); t = talk(1.6); early = textedit_text(); took = words_come(t, 2, 60); time.sleep(2); text, log = textedit_text() or "", log_from(at)
    say("in the letter when the second one ended:", repr(early), "| both there after", took); trace(log); held_up = re.findall(r"modifiers still held.*", log)
    check("a second dictation ends while the first is still being written: both arrive", took is not None and "old clipboard" not in text, repr(text)); check("the second one does not wait for a Command key nobody holds", not held_up, held_up); check("two waiting dictations: the old clipboard is back", board() == f"old clipboard waiting-{n}", repr(board()))


def more_waiting():
    for n in (2, 3): two_waiting(n)


def quit_at_once():
    open_doc("quit"); old = "old clipboard quit"; took = words_come(talk()); quit_app(); time.sleep(0.5); check("quitting right after the words: the old clipboard is back", took is not None and board() == old and not pid_of("Rekounts"), f"clipboard {board()!r}, letter {textedit_text()!r}"); fresh("again")


def how_late_is_textedit():
    how_late("idle Mac: when does TextEdit read the clipboard?", 20)


def busy_mac(times=20):
    """Half of the processors at work, as with a video or a backup. With all of them the speech engine needs more than a minute for two seconds of speech."""
    load.extend(subprocess.Popen(["/bin/sh", "-c", "while :; do :; done"]) for _ in range(max(1, os.cpu_count() // 2))); time.sleep(3); sh("uptime"); kinds, back = [], []
    try:
        how_late(f"busy Mac, {len(load)} endless loops on {os.cpu_count()} processors: when does TextEdit read the clipboard?", 30)
        for n in range(times):
            if time.time() > END: say("time is up after", n); break
            open_doc(f"busy-{n + 1}"); kinds.append(speak(f"busy-{n + 1}", 2.2, limit=60)); time.sleep(0.8); back.append(board() == f"old clipboard busy-{n + 1}")
        shot("busy"); check(f"busy Mac, {len(kinds)} dictations: the words arrive every time", kinds and all(k == "the words" for k in kinds), {k: kinds.count(k) for k in set(kinds)}); check(f"busy Mac, {len(back)} dictations: the old clipboard is back every time", back and all(back), f"{sum(back)} of {len(back)}")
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


def can_unlock():
    """Never lock a machine whose password we do not know: every test after that would be worthless."""
    lost.LOCKS = check("test setup: this Mac can be unlocked with our password", not sh(["dscl", ".", "-authonly", os.environ.get("USER", "runner"), PASSWORD])[0])


def nap_and_lock():
    if not lost.LOCKS: return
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


MARK = Path("/tmp/e2e-ready")          # written when this Mac has the microphone, the test user and the allowed app


def app_not_running(): quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False)
def all_ready(): MARK.touch()


if __name__ == "__main__":
    first = (watch_keys,) if MARK.exists() else (app_not_running, machine, microphone, prepare, ready, all_ready)
    parts = {"paste": (late_program, held_back, own_paste, two_in_a_row, two_waiting, quit_at_once, loan, own_menu, own_copy), "busy": (how_late_is_textedit, busy_mac), "before": (two_waiting, more_waiting, late_program, loan, own_menu), "quiet": (nap_on, quits, still_allowed, can_unlock, control_program, nap_and_lock, nap_and_idle, lock_screen, many_locks)}[PART]
    for s in first + parts:
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
