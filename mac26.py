"""The first complete dictation on macOS 26, Apple Silicon. first: start, permissions, dictation, late Cmd+V, own Cmd+V, quitting, the icon in the list. second: update from the preview people have now, eight quits. Throwaway check."""
import signal
import confirm, suite
from confirm import *

CLICKS = []


def within(seconds, what, fn, *a):
    """If System Settings look different here and my clicks do not fit, that must not eat the whole time."""
    def stop(*_): raise TimeoutError(f"no end after {seconds} s")
    signal.signal(signal.SIGALRM, stop); signal.alarm(seconds)
    try: return fn(*a)
    except Exception as e: say(f"{what} did not work: {type(e).__name__}: {e}"); shot(f"{what}-stopped".replace(" ", "-")); dump("System Settings", "settings-26"); return None
    finally: signal.alarm(0)


def clipboard_rules():
    """macOS can ask before a program reads what another one copied. 0 = default, 1 = asks, 2 = always allowed, 3 = never."""
    pb = AppKit.NSPasteboard.generalPasteboard(); say("reading the clipboard without the person's doing:", pb.accessBehavior() if pb.respondsToSelector_("accessBehavior") else "no such rule on this macOS")


def by_script(why):
    say(f"PERMISSIONS SET BY SCRIPT, not by clicks: {why}"); quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, requirement()[1]); launch(); return all_allowed("permissions set by script")


def first_start():
    install(NEW, "new"); sh("shasum -a 256 new/*.dmg"); launch(); shot("1-first-start"); say("windows, front to back:", windows()); say("Rekounts says:", state()); CLICKS.append(bool(within(170, "clicking through the setup", allow_everything, "1-setup")))
    if not CLICKS[0]: by_script("my clicks did not get through the setup of this macOS version")


def first_dictation(): dictate("1-first-dictation"); say("windows after the first dictation (a question of macOS would be here):", windows())


def update_with_clicks():
    ok = within(230, "the documented update", update)
    if any("nothing is missing" in what and good for good, what, _ in results[-12:]): return
    by_script("my clicks did not get through the update on this macOS version"); dictate("after-the-update-by-script")


if __name__ == "__main__":
    subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run({"first": (machine, screen, microphone, prepare, clipboard_rules, first_start, first_dictation, late, own, suite.quit_at_once, new_icon), "second": (old_version, old_icon, before_waiting, update_with_clicks, suite.own_menu, after_waiting, suite.quits)}[sys.argv[1]])
