"""Is Rekounts asleep, slow or stuck behind the lock screen, and is it alive after unlocking? Throwaway check on a machine that is deleted afterwards."""
import lost, lost2
from lost2 import *
from final import look_at, screen

END = T0 + 8.5 * 60


def own_password():
    users = "/var/db/dslocal/nodes/Default/users"; sh(f"sudo {sys.executable} same_password.py {users}/{ADMIN}.plist {users}/runner.plist"); sh("sudo killall opendirectoryd", show=False); time.sleep(4)
    say("the signed-in user of this machine now has our password:", sh(f"dscl . -authonly runner {PASSWORD}")[0] == 0); sh("sysadminctl -screenLock status 2>&1; pmset -g | grep -i -E 'displaysleep| sleep '; echo NSAppSleepDisabled: $(defaults read NSGlobalDomain NSAppSleepDisabled 2>&1)")


def cpu(pid): return sh(f"ps -o state=,pri=,time= -p {pid}", show=False)[1].strip()


def watch(pid, seconds, what, every=2.0):
    """Processor time and new log lines, step by step."""
    size, t = log_size(), time.time()
    while time.time() - t < seconds:
        time.sleep(every); new = log_from(size); size += len(new.encode()); say(f"{what} +{time.time() - t:4.1f} s | state, priority, processor time: {cpu(pid)} | new in the log:", [x[11:150] for x in new.splitlines()] or "nothing")


def macos_notes(minutes=3):
    """What macOS itself wrote about our app: put to sleep, slowed down, or left alone?"""
    sh(f"log show --style compact --last {minutes}m --predicate '(process == \"runningboardd\" OR process == \"launchservicesd\" OR process == \"loginwindow\" OR process == \"appnapd\") AND eventMessage CONTAINS[c] \"rekounts\"' 2>/dev/null | cut -c1-330 | tail -n 40", timeout=60, limit=9000)


def back_again(name, pid, before):
    """The first seconds after unlocking or waking, then one normal dictation."""
    watch(pid, 8, "awake", 1.5); look_at(pid, f"{name}-awake"); say("the same process:", pid_of("Rekounts") == pid, "| typed meanwhile:", repr(textedit_text()), "| new in History:", entries()[len(before):]); shot(f"{name}-back"); dictate(f"{name}-then-dictate", wait=60)


def display_sleep():
    fresh("display-sleep"); pid, before = pid_of("Rekounts"), entries(); look_at(pid, "display-before"); sh("pmset displaysleepnow"); watch(pid, 10, "display off", 3); asleep = bool(Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID())); say("display asleep:", asleep, "| locked:", locked()); look_at(pid, "display-asleep")
    sh("caffeinate -u -t 3"); time.sleep(1.5); say("display asleep:", bool(Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID())), "| locked:", locked())
    if locked() and not unlock(): return check("display sleep: possible to test", False, "the Mac stayed locked")
    check("the display really slept", asleep); back_again("display-sleep", pid, before)


def lock_and_back(name, hold, talk, away):
    """Control+Command+Q, `hold` seconds on the keys, `away` seconds behind the lock screen, unlock with the password, one dictation."""
    pid, at, before = pid_of("Rekounts"), log_size(), entries(); look_at(pid, f"{name}-before"); p = subprocess.Popen(["afplay", str(CLIP)]) if talk else None; time.sleep(0.5)
    press_the_lock_keys(); time.sleep(hold); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); t = time.time()
    while not locked() and time.time() - t < 6: time.sleep(0.05)
    say("locked:", locked()); trace(log_from(at)); watch(pid, away / 2, "locked"); look_at(pid, f"{name}-locked-1"); size = log_size(); hotkey_down(); time.sleep(2); say("LOCKED, hotkey held (control, command):", held(), "| new in the log:", repr(log_from(size)[-300:])); hotkey_up(); watch(pid, away / 2, "locked"); look_at(pid, f"{name}-locked-2"); shot(f"{name}-locked")
    lost.LOCKS = check(f"{name}: the Mac can be unlocked again", locked() and unlock()); p and p.wait()
    if lost.LOCKS: back_again(name, pid, before); trace(log_from(at)); macos_notes()


def lock_while_talking(): fresh("lock-talking"); lock_and_back("lock-talking", 1.2, True, 24)          # long on the keys: there is something to transcribe
def lock_quickly():
    if lost.LOCKS: lock_and_back("lock-quick", 0.05, False, 16)          # like a person; Rekounts is not restarted in between


if __name__ == "__main__":
    for s in (machine, screen, microphone, prepare, ready, own_password, display_sleep, lock_while_talking, lock_quickly, b_control_03, b_command_03, b_control_08):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
