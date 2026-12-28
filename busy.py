"""first: does a busy Mac get the old clipboard instead of the dictation?  second: behind the lock screen with App Nap on, and the old version there. Throwaway check."""
import signal
import lost, lost2, behind
from behind import *

PART = sys.argv[1]; END = T0 + (6 if PART == "first" else 6.5) * 60


def open_doc(name):
    doc = OUT / f"{name}.txt"; doc.write_text(""); sh(["open", "-a", "TextEdit", str(doc)], show=False); time.sleep(2.2)
    pb = AppKit.NSPasteboard.generalPasteboard(); pb.clearContents(); pb.setString_forType_(f"old clipboard {name}", "public.utf8-plain-text")


def speak(name, secs=3.0, late=None, limit=90):
    """One short dictation. What arrives: the words, the old clipboard, or nothing? late = Cmd+V reaches the text program so many seconds later."""
    helper = None if late is None else subprocess.Popen([sys.executable, "late_paste.py", str(late), str(pid_of("Rekounts"))], stdout=subprocess.PIPE, text=True); helper and helper.stdout.readline()
    n = len(watcher()); hotkey_down(); time.sleep(0.5); subprocess.run(["afplay", "-t", str(secs), str(CLIP)]); time.sleep(0.2); hotkey_up(); t, sent, text = time.time(), None, ""
    if helper: note = helper.stdout.readline().strip()
    while not helper and time.time() - t < limit and sent is None: sent = next((x for x in watcher()[n:] if "key down key=9 " in x), None); time.sleep(0.02)
    pasted = time.time() - t
    while time.time() - t < pasted + 6 and not text: text = textedit_text() or ""; time.sleep(0.05)
    time.sleep(0.4); text = textedit_text() or ""; kind = "the words" if "fellow" in words(text) else "THE OLD CLIPBOARD" if "old clipboard" in text else "nothing" if not text else "something else"
    say(f"{name}: Cmd+V {pasted:.1f} s after release{' (' + note + ')' if helper else ''} | arrived: {kind} | {text!r} | clipboard back: {sh(['pbpaste'], show=False)[1]!r}"); return kind


def controlled():
    for late in (0.0, 0.5): open_doc(f"late-{late}"); kind = speak(f"late-{late}", late=late); shot(f"late-{late}"); check(f"the text program reacts {late} s late: the words arrive", kind == "the words", kind)


def how_late(what, times):
    sh(["open", "-a", "TextEdit", str(OUT / "latency.txt")], show=False) if (OUT / "latency.txt").exists() else open_doc("latency"); time.sleep(1.5); say(what); sh([sys.executable, "latency.py", str(times)], timeout=150)


def idle_reading(): how_late("idle Mac", 15)


def busy():
    load = [subprocess.Popen(["/bin/sh", "-c", "while :; do :; done"]) for _ in range(2 * os.cpu_count())]; time.sleep(3); sh("uptime")
    try:
        how_late(f"busy Mac, {len(load)} endless loops on {os.cpu_count()} processors", 25); kinds = []
        for n in range(6):
            if time.time() > END: break
            open_doc(f"busy-{n + 1}"); kinds.append(speak(f"busy-{n + 1}"))
        shot("busy"); check("busy Mac: the words arrive every time", kinds and all(k == "the words" for k in kinds), kinds)
    finally: [p.kill() for p in load]


# --- second part -----------------------------------------------------------------------------------
def nap_on(): sh("defaults delete NSGlobalDomain NSAppSleepDisabled; defaults read NSGlobalDomain NSAppSleepDisabled 2>&1 | tail -1"); own_password()


def nap_lock():
    """App Nap as on every normal Mac: more than a minute behind the lock screen, then dictate at once."""
    fresh("nap"); pid = pid_of("Rekounts"); open_doc("nap-dictation"); look_at(pid, "nap-before"); press_the_lock_keys(); time.sleep(0.05); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); time.sleep(1); say("locked:", locked()); watch(pid, 75, "locked", 8); look_at(pid, "nap-locked")
    if check("App Nap: the Mac can be unlocked again", locked() and unlock()): say("the same process:", pid_of("Rekounts") == pid, "|", cpu(pid)); kind = speak("nap-dictation"); check("App Nap on: the dictation right after unlocking arrives", kind == "the words", kind); shot("nap-after"); look_at(pid, "nap-after")


def old_version_locked():
    behind.macos_notes = lambda *a: None          # long and it said nothing useful
    quit_app(); install(OLD, "old"); grant(BID, THREE, requirement()[1]); fresh("old-lock")
    for n in (1, 2, 3):
        if time.time() < END: lock_and_back(f"old-lock-{n}", 1.2, True, 20)


if __name__ == "__main__":
    steps = {"first": (machine, microphone, prepare, ready, controlled, idle_reading, busy), "second": (prepare, nap_on, nap_lock, old_version_locked)}[PART]
    for s in steps:
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
