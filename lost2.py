"""Lost key releases, second part: what does macOS hide, what if a release IS lost, and what does the lock shortcut do? Throwaway check."""
import lost
from lost import *

END = T0 + 7.5 * 60


# --- a key from the keyboard driver's side, one level below the usual way --------------------------
def driver_flags(code, flags):
    k, me, u32 = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit"), ctypes.CDLL(None), ctypes.c_uint32
    class Pt(ctypes.Structure): _fields_ = [("x", ctypes.c_int16), ("y", ctypes.c_int16)]
    k.IOServiceMatching.restype = ctypes.c_void_p; k.IOServiceGetMatchingService.argtypes = [u32, ctypes.c_void_p]; k.IOServiceGetMatchingService.restype = u32
    k.IOHIDPostEvent.argtypes = [u32, u32, Pt, ctypes.c_void_p, u32, u32, u32]
    conn = u32(); k.IOServiceOpen(k.IOServiceGetMatchingService(0, k.IOServiceMatching(b"IOHIDSystem")), u32.in_dll(me, "mach_task_self_"), 1, ctypes.byref(conn))
    data = (ctypes.c_ubyte * 64)(); data[8] = code          # NXEventData.key.keyCode
    r = k.IOHIDPostEvent(conn, 12, Pt(0, 0), data, 2, flags, 1); k.IOServiceClose(conn); return r


def what_is_hidden():
    n = len(watcher()); key(KEY_A + 11, True, 0); key(KEY_A + 11, False, 0); lone(CTRL); time.sleep(0.4); say("normally the watcher sees B and Control:", seen_since(n))
    carbon.EnableSecureEventInput(); time.sleep(0.2); n = len(watcher()); key(KEY_A + 11, True, 0); key(KEY_A + 11, False, 0); lone(CTRL); time.sleep(0.4); say("while a password field is active it sees:", seen_since(n))
    n = len(watcher()); r = [driver_flags(CTRL, F_CTRL)]; time.sleep(0.2); h = held(); r.append(driver_flags(CTRL, 0)); time.sleep(0.4); say("Control from the driver's side, password field active:", seen_since(n), "codes:", r, "held in between:", h, "after:", held()); carbon.DisableSecureEventInput()


def driver_release(k):
    a = driver_flags(k, F[k]); time.sleep(0.4); carbon.EnableSecureEventInput(); time.sleep(0.2); b = driver_flags(k, 0); time.sleep(0.2); carbon.DisableSecureEventInput(); say("pressed and released from the driver's side:", a, b)


def swallowed_release(k):
    p = subprocess.Popen([sys.executable, "swallow.py", str(k), hex(F[k] & 0xFF0000)], stdout=subprocess.PIPE, text=True); say("the program that swallows a release:", p.stdout.readline().strip())
    key(k, True, F[k]); time.sleep(0.4); key(k, False, 0); say(p.stdout.readline().strip() or "nothing swallowed"); p.wait(25); time.sleep(0.5)


def a_driver(): experiment("A-control-from-the-driver-in-password-field", CTRL, driver_release)
def d_control(): experiment("D-control-release-swallowed", CTRL, swallowed_release)
def d_command(): experiment("D-command-release-swallowed", CMD, swallowed_release)


# --- the lock ---------------------------------------------------------------------------------------
def c_lock():
    """A plain Control+Command+Q while somebody talks, Rekounts running. Then, still locked, hold the hotkey."""
    sh("sudo security authorizationdb read system.login.screensaver 2>/dev/null | grep -A3 '<key>rule'"); sh("sudo security authorizationdb write system.login.screensaver authenticate-session-owner-or-admin")
    name = "C-plain-lock"; fresh(name); before, at, n = entries(), log_size(), len(watcher()); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.5)
    press_the_lock_keys(); time.sleep(0.05); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); time.sleep(1.5)
    say("locked:", locked(), "| Rekounts:", doing(at), "| the watcher saw:", seen_since(n)); p.wait(); time.sleep(6); trace(log_from(at)); new = entries()[len(before):]
    check("C. Control+Command+Q: nothing is kept", not new, f"state {doing(at)}, History {new}"); clip = clipboard(); fill_clipboard("clipboard before the lock screen")

    before, at, n = entries(), log_size(), len(watcher()); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.3); hotkey_down(); time.sleep(6); say("LOCKED, hotkey held; Rekounts:", doing(at)); shot("C-locked-hotkey-held"); hotkey_up(); p.wait()
    t = time.time()
    while time.time() - t < 30 and entries() == before: time.sleep(0.3)
    time.sleep(3); shot("C-locked-after"); trace(log_from(at)); new = entries()[len(before):]; say("the watcher saw:", seen_since(n)); say("clipboard:", sh(["pbpaste"], show=False)[1][:80])
    check("C. on the lock screen the hotkey does not record", doing(at) == "IDLE" and not new and "HOLD_PENDING" not in log_from(at), f"History {new}")
    lost.LOCKS = check("the Mac can be unlocked in this test", unlock_as_admin()); say("the letter now:", repr(textedit_text()))


def unlock_as_admin():
    if unlock(): return True
    for keys in ((ADMIN, 48, PASSWORD, 36),):          # name, Tab, password, Return
        for k in keys:
            type_text(k) if isinstance(k, str) else stroke(k); time.sleep(0.4)
        time.sleep(4); shot("lock-screen-name-and-password")
    return not locked()


if __name__ == "__main__":
    for s in (machine, microphone, prepare, ready, what_is_hidden, d_control, d_command, a_driver, c_lock, b_control_03, b_command_03, b_control_08, c_slow):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
