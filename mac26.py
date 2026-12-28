"""Exactly the published Mac file on macOS 26. needed: update from 0.5.2 the way the guide says it, dictation, late Cmd+V, own Cmd+V, quitting. newuser: a new person follows the guide. quits: eight quick quits and two texts in a row. Throwaway check."""
from guide26 import *


def start_over():
    """Forget everything but the speech model, then follow the guide like somebody who has never had Rekounts."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID]); sh(["rm", "-rf", "/Applications/Rekounts.app"])
    for name in ("config.json", "history.db", "history.db-wal", "history.db-shm"): (DATA / name).unlink(missing_ok=True)


PARTS = {"needed": (about, machine, screen, microphone, prepare, own_password, old_version, update_1_quit, update_2_replace, update_3_minus, update_4_open, update_5_allow, update_6_dictate, late, own, suite.quit_at_once),
         "newuser": (start_over, install_new, start_new, links, allow_new, reopen_new, dictate_new),
         "quits": (suite.quits, suite.own_menu, after_waiting)}
if __name__ == "__main__":
    subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); run(PARTS[sys.argv[1]])
