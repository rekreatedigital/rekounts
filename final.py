"""Acceptance of the 0.5.2 Mac preview: new user, update from 0.5.0, a lost key release, Nano. Throwaway check.

first:  1. a new user who only answers what can be seen, 2. the update by the published steps
second: 3. a key release that never arrives, 4. Nano (Apple Silicon)
"""
import lost, lost2, newuser
from lost2 import *
from newuser import KEYSTROKES, CONTROL, windows, click_in, answer

PART = sys.argv[1] if len(sys.argv) > 1 else "first"
END = T0 + (6.5 if PART == "first" else 4.5) * 60
ROWS = ("Microphone", "Accessibility", "Input Monitoring")          # top to bottom in the new window
LIST = {KEYSTROKES: "Input Monitoring", CONTROL: "Accessibility"}


def screen():
    """GitHub's Apple Silicon machines have a tiny screen. Take the size of a MacBook where that is possible."""
    d = Quartz.CGMainDisplayID(); modes = {(Quartz.CGDisplayModeGetWidth(m), Quartz.CGDisplayModeGetHeight(m)): m for m in Quartz.CGDisplayCopyAllDisplayModes(d, None) or []}
    now = Quartz.CGDisplayPixelsWide(d), Quartz.CGDisplayPixelsHigh(d); say("screen:", now, "| possible:", sorted(modes))
    if now[0] < 1400:
        want = next((s for s in ((1440, 900), (1470, 956), (1512, 982), (1280, 800), (1920, 1080)) if s in modes), None)
        if want: say("changing to", want, "->", Quartz.CGDisplaySetDisplayMode(d, modes[want], None)); time.sleep(3)
        say("screen now:", (Quartz.CGDisplayPixelsWide(d), Quartz.CGDisplayPixelsHigh(d)))


def part_visible(owner, title=""):
    """How much of a window can be seen, and can its button 'Open System Settings' be seen?"""
    ws = windows(); i = next((i for i, w in enumerate(ws) if w[0] == owner and title in w[1]), None)
    if i is None: return 0, False, "not on the screen"
    free = lambda px, py: not any(a[2] <= px <= a[2] + a[4] and a[3] <= py <= a[3] + a[5] for a in ws[:i])
    x, y, w, h = ws[i][2:]; pts = [free(x + w * (c + 0.5) / 20, y + h * (r + 0.5) / 10) for c in range(20) for r in range(10)]; seen = round(100 * sum(pts) / len(pts)); b = False
    for win in attr(app_element(owner), "AXWindows") or []:
        if title in str(attr(win, "AXTitle")):
            for _, e, _ in tree(win):
                if attr(e, "AXRole") == "AXButton" and attr(e, "AXTitle") == "Open System Settings":
                    _, p = AX.AXValueGetValue(attr(e, "AXPosition"), AX.kAXValueCGPointType, None); _, s = AX.AXValueGetValue(attr(e, "AXSize"), AX.kAXValueCGSizeType, None); b = free(p.x + s.width / 2, p.y + s.height / 2)
    return seen, b, f"{seen}% visible, its button {'visible' if b else 'covered'}"


def counts(which): return remembered(which) == "on for THIS build"


def follow_macos(tag):
    """Answer the questions of macOS that can be seen, front one first, and switch Rekounts on in the list that opens."""
    asked = False
    for _ in range(3):
        q = next((w[1] for w in windows() if w[0] == "universalAccessAuthWarn"), None)
        if q is None: return asked
        seen, b, text = part_visible("universalAccessAuthWarn", q); say(f"macOS's question '{q}' is {text}"); asked = True
        if not b: return asked
        answer(q, "Open System Settings"); which = LIST.get(q)
        for _ in range(24):
            time.sleep(0.4)
            if showing() == which: break
        time.sleep(0.8); say("System Settings shows:", showing(), "| Rekounts is in the list:", row()[0] is not None)
        if which: switch(which, True, tag); time.sleep(1.2)
    return asked


def allow_everything(tag):
    """The guide: Allow... for the microphone, then Accessibility, then Input Monitoring; 'Later' when asked; then quit and reopen."""
    CHOICE[0] = "Later"
    for which in ROWS:
        for n in range(3):
            s = state()
            if not isinstance(s, dict) or s.get(which) == "Allowed" or counts(which): say(f"{which}: done" + ("" if n else " before it was its turn")); break
            click_in(which, "Allow"); time.sleep(2.5); shot(f"{tag}-Allow-{which}-{n + 1}"); asked = False
            if which == "Microphone": say("the microphone question is", newuser.visible("UserNotificationCenter")); say("answered:", button("UserNotificationCenter", ("Allow", "OK"))); time.sleep(1.5)
            else: asked = follow_macos(tag)
            if which == "Input Monitoring" and not asked: say("macOS does not ask about Input Monitoring; the guide says: carry on"); break
    time.sleep(1.2); say("Rekounts says:", state(), "| macOS remembers:", {n: remembered(n) for n in PANES}); shot(f"{tag}-done"); quit_by_button(); launch(); return all_allowed(f"{tag}: after reopening nothing is missing")


def dictate_or_follow_the_guide(name):
    if (dictate(name) or "").strip(): return
    say("The guide says now: Open Settings next to Input Monitoring"); shot(f"{name}-nothing-came")
    if isinstance(state(), str): return say("Rekounts' window is not open, nothing to press")
    click_in("Input Monitoring", "Open Settings"); time.sleep(4); switch("Input Monitoring", True, name); quit_by_button(); launch(); dictate(f"{name}-second-try")


def question_at_start(what):
    say("windows, front to back:", windows()); return part_visible("universalAccessAuthWarn", KEYSTROKES), what


def new_user():
    install(NEW, "new"); sh(["shasum", "-a", "256", str(NEW)]); launch(); shot("1-first-start"); (seen, b, text), _ = question_at_start("first start")
    check("1. macOS's question about Input Monitoring can be seen and answered at the first start", b, text)
    allow_everything("1-new-user"); dictate_or_follow_the_guide("1-new-user-first-dictation")


def update_from_050():
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID]); install(OLD, "old"); grant(BID, THREE, requirement()[1]); launch(); all_allowed("2. 0.5.0 is installed and allowed"); dictate("2-before-the-update", **SHORT)
    set_config(sound_volume=0.05); quit_app(); before = entries(); install(NEW, "new"); sh("killall 'System Settings'", show=False); time.sleep(1); ASKED.clear()
    for which in ("Accessibility", "Input Monitoring"): minus(which, "2")
    launch(); shot("2-opened-after-the-update"); (seen, b, text), _ = question_at_start("after the update"); say("macOS's question about Input Monitoring at this start:", text); say("Rekounts says:", state())
    allow_everything("2-update"); dictate_or_follow_the_guide("2-after-the-update")
    c = json.loads((DATA / "config.json").read_text()); check("2. settings survive the update", c.get("sound_volume") == 0.05, c.get("sound_volume")); now = entries(); check("2. History survives the update", before and now[:len(before)] == before, f"{len(before)} before, {len(now)} now")


# --- second part ------------------------------------------------------------------------------------
def still_allowed():
    launch(); s = state(); say("Rekounts says:", s)
    if isinstance(s, dict): say("something is missing; writing the permissions into macOS's list so that the next tests can run"); quit_app(); grant(BID, THREE, requirement()[1])


def dropped(name, run):
    at = log_size(); run(); text = log_from(at); n = text.count("dropped a key"); check(f"{name}: the log says 'dropped a key'", n >= 1, f"{n} times")


def look_at(pid, tag):
    sh(f"ps -o pid,state,pri,nice,pcpu,time -p {pid}"); sh(f"sudo taskinfo {pid} 2>/dev/null | grep -i -E 'suppress|suspend|throttle|darwin|role|latency|run state|App Nap|boost' | head -30"); sh(["sample", str(pid), "2", "-file", str(OUT / f"sample-{tag}.txt")], show=False, timeout=40)


def c_lock_watch():
    """Control+Command+Q while somebody talks: nothing may be kept. And what does Rekounts do behind the lock screen?"""
    name = "C-plain-lock"; fresh(name); pid = pid_of("Rekounts"); look_at(pid, "before-the-lock"); before, at, n = entries(), log_size(), len(watcher()); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.5)
    press_the_lock_keys(); time.sleep(0.05); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); t = time.time()
    while not locked() and time.time() - t < 6: time.sleep(0.05)
    say("locked:", locked(), f"{time.time() - t:.2f} s after the keys were up | the watcher saw:", seen_since(n)); p.wait(); time.sleep(3)
    say("log so far:"); trace(log_from(at)); size = log_size(); look_at(pid, "locked-1"); time.sleep(8); say("new log lines in the last 10 s:", log_size() - size, "bytes")
    n = len(watcher()); size = log_size(); hotkey_down(); time.sleep(3); say("LOCKED, hotkey held (control, command):", held(), "| Rekounts:", doing(at)); hotkey_up(); time.sleep(12); say("the watcher saw:", seen_since(n)); say("Rekounts wrote:", repr(log_from(size)[-600:])); look_at(pid, "locked-2"); shot("C-locked")
    new = entries()[len(before):]; check("C. Control+Command+Q: nothing is kept", not new, f"History {new}"); check("C. Rekounts is still working behind the lock screen", log_size() > size, "its log goes on" if log_size() > size else "nothing in its log although the hotkey was held")


def d_control_fixed(): dropped("D-control", d_control)
def d_command_fixed(): dropped("D-command", d_command)
def nano(): quit_app(); set_config(model="cohere-nano", language="en"); launch(); dictate("4-nano")


if __name__ == "__main__":
    parts = {"first": (machine, screen, microphone, prepare, new_user, update_from_050), "second": (prepare, still_allowed, d_control_fixed, d_command_fixed) + ((nano,) if os.uname().machine == "arm64" else ()) + (c_lock_watch,)}
    for s in parts[PART]:
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    if LOG.exists(): (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x))
    finish()
