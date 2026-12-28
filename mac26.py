"""Exactly the published Mac file. needed: update from 0.5.2 with the documented steps, dictation, late Cmd+V, own Cmd+V, quitting. newuser: a new person sets it up with visible clicks. quits: eight quick quits and two texts in a row. Throwaway check."""
import signal
import confirm, suite
from confirm import *

DIALOGS = ("universalAccessAuthWarn", "UserNotificationCenter", "CoreServicesUIAgent", "SecurityAgent", "coreautha")


def within(seconds, what, fn, *args):
    """If System Settings look different here and my clicks do not fit, that must not eat the whole time."""
    def too_long(*_): raise TimeoutError(f"no end after {seconds} s")
    signal.signal(signal.SIGALRM, too_long); signal.alarm(seconds)
    try: return fn(*args)
    except Exception as e: say(f"{what} did not work: {type(e).__name__}: {e}"); shot(f"{what}-stopped".replace(" ", "-")); dump("System Settings", "settings-26"); return None
    finally: signal.alarm(0)


def about():
    """Which macOS, and may a program read what another one copied? 0 = default, 1 = asks, 2 = always, 3 = never."""
    sh("sw_vers; uname -m; cat out/source.txt"); pb = AppKit.NSPasteboard.generalPasteboard(); say("reading the clipboard without the person's doing:", pb.accessBehavior() if pb.respondsToSelector_("accessBehavior") else "no such rule on this macOS")


def questions(when):
    """A question of macOS that nobody expects (clipboard, automation ...) would be a window of one of these programs."""
    w = windows(); say(f"windows {when}, front to back:", w); q = [x for x in w if x[0] in DIALOGS]; check(f"{when}: macOS asks nothing unexpected", not q, q); q and shot(f"question-{when}".replace(" ", "-"))


def by_script(why):
    say(f"PERMISSIONS SET BY SCRIPT, not by clicks: {why}"); quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, requirement()[1]); launch(); return all_allowed("permissions set by script")


def allowed_now():
    s = state(); return isinstance(s, str) or all(v == "Allowed" for v in s.values())


def update_with_clicks():
    n = len(results); within(260, "the documented update", update)
    if allowed_now() and any("spoken words arrive" in what and good for good, what, _ in results[n:]): return
    by_script("my clicks did not get through the update on this macOS version"); dictate("after-the-update-by-script")


def after_update(): questions("after the update and a dictation")


def new_person():
    """Forget everything but the speech model, then start like somebody who has never had Rekounts."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID])
    for name in ("config.json", "history.db", "history.db-wal", "history.db-shm"): (DATA / name).unlink(missing_ok=True)
    install(NEW, "new"); launch(); shot("new-1-first-start"); say("windows, front to back:", windows()); say("Rekounts says:", state()); within(200, "clicking through the setup", allow_everything, "new-2-setup")
    if not check("new user: everything allowed with visible clicks only", allowed_now(), state()): by_script("my clicks did not get through the setup of this macOS version")


def first_dictation(): dictate("new-3-first-dictation"); questions("after a new user's first dictation")
def the_icon(): small_icon("new"); pane("Accessibility"); time.sleep(1); shot("accessibility-list"); sh("killall 'System Settings'", show=False)


PARTS = {"needed": (about, machine, screen, microphone, prepare, old_version, update_with_clicks, after_update, late, own, suite.quit_at_once),
         "newuser": (new_person, first_dictation, the_icon),
         "quits": (suite.quits, suite.own_menu, after_waiting)}
if __name__ == "__main__":
    subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); run(PARTS[sys.argv[1]])
