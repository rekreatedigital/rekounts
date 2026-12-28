"""Does a key release that Rekounts cannot see make it record by itself? Throwaway check for one release."""
from mac import *
from update import *

END = T0 + 7.5 * 60
KEY_A, KEY_C, KEY_V, KEY_Q = 0, 8, 9, 12
F, NAME, OTHER = {CTRL: F_CTRL, CMD: F_CMD}, {CTRL: "Control", CMD: "Command"}, {CTRL: CMD, CMD: CTRL}
LETTER = "My own letter. Nobody may change it."
carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
login = ctypes.CDLL("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login")
BY_KEYS = [True]          # does Control+Command+Q from a program lock this Mac? Otherwise lock through macOS itself.


# --- looking ---------------------------------------------------------------------------------------
def entries():
    c = sqlite3.connect(f"file:{DATA / 'history.db'}?mode=ro", uri=True)
    try: return c.execute("SELECT id, cleaned_text, round(duration_s, 1), inserted FROM entries ORDER BY id").fetchall()
    finally: c.close()


def doing(at):
    """What Rekounts is doing, from its own debug log."""
    s = re.findall(r"gesture: \w+ -> (\w+)", log_from(at)); return s[-1] if s else "IDLE"


def trace(text):
    for line in text.splitlines():
        if any(k in line for k in ("combo:", "gesture:", "hotkey", "controller", "insert", "WARNING", "ERROR")) and " httpx " not in line: print("      log:", line[11:230], flush=True)


def watcher(): return (OUT / "events.log").read_text().splitlines()
def seen_since(n): return [x.split(" from_pid")[0] for x in watcher()[n:] if "mouse" not in x]
def locked(): return bool((Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked", 0))


# --- doing -----------------------------------------------------------------------------------------
def shortcut(letter): key(CMD, True, F_CMD); time.sleep(0.06); key(letter, True, F_CMD); time.sleep(0.05); key(letter, False, F_CMD); time.sleep(0.04); key(CMD, False, 0)
def lone(k): key(k, True, F[k]); time.sleep(0.09); key(k, False, 0)


def two_quick_ones(stuck):
    if stuck == CTRL: shortcut(KEY_A); time.sleep(0.12); shortcut(KEY_C)
    else: lone(CTRL); time.sleep(0.12); lone(CTRL)


def fresh(name):
    quit_app(); at = log_size(); sh(["open", "--env", "REKOUNTS_LOG_LEVEL=DEBUG", "-a", APP], show=False); t = time.time()
    while time.time() - t < 120 and "Rekounts started" not in log_from(at): time.sleep(0.3)
    say("Rekounts started with its debug log:", "Rekounts started" in log_from(at)); time.sleep(1.5)
    doc = OUT / f"{name}.txt"; doc.write_text(LETTER); sh(["open", "-a", "TextEdit", str(doc)], show=False); time.sleep(2.5); say("in front:", front(), "| the letter:", repr(textedit_text()))


def let_go_normally(k): key(k, True, F[k]); time.sleep(0.4); key(k, False, 0)


def let_go_in_a_password_field(k):
    key(k, True, F[k]); time.sleep(0.4); a = carbon.EnableSecureEventInput(); time.sleep(0.2); on = bool(carbon.IsSecureEventInputEnabled())
    key(k, False, 0); time.sleep(0.2); b = carbon.DisableSecureEventInput(); say(f"secure input was on while {NAME[k]} came up:", on, f"(codes {a}, {b}); on now:", bool(carbon.IsSecureEventInputEnabled()))


def press_the_lock_keys():
    key(CTRL, True, F_CTRL); time.sleep(0.06); key(CMD, True, F_CTRL | F_CMD); time.sleep(0.08); key(KEY_Q, True, F_CTRL | F_CMD); time.sleep(0.04); key(KEY_Q, False, F_CTRL | F_CMD)
    if not BY_KEYS[0]: login.SACLockScreenImmediate()


def unlock():
    for n in range(3):
        if not locked(): return True
        key(56, True, 0x20002); key(56, False, 0); time.sleep(1.0); type_text(PASSWORD); time.sleep(0.3); stroke(36)
        for _ in range(12):
            time.sleep(0.4)
            if not locked(): say("unlocked with the password, try", n + 1); time.sleep(1.2); return True
        shot(f"still-locked-{n}")
    say("could NOT unlock"); return False


def lock_and_let_go(gap):
    """Control+Command+Q. The other key comes up at once, `stuck` comes up `gap` seconds later, on the lock screen. Then unlock."""
    def lose(stuck):
        press_the_lock_keys(); time.sleep(0.02); key(OTHER[stuck], False, F[stuck]); time.sleep(gap); was = locked(); key(stuck, False, 0)
        time.sleep(1.2); say(f"{NAME[OTHER[stuck]]} up at once, {NAME[stuck]} {gap} s later; locked at that moment: {was}; locked a second later: {locked()}"); unlock()
    return lose


# --- A and B ---------------------------------------------------------------------------------------
def experiment(name, stuck, lose):
    fresh(name); before, at, n = entries(), log_size(), len(watcher())
    lose(stuck); time.sleep(0.6); say("held according to macOS (control, command):", held(), "| another key watcher saw:", seen_since(n))
    if locked(): return check(f"{name}: possible to test", False, "the Mac stayed locked")
    say("in front:", front()); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.4); two_quick_ones(stuck); time.sleep(1.5); now = doing(at); shot(f"{name}-listening"); p.wait(); time.sleep(0.6)
    say("Rekounts after two ordinary shortcuts:", now, "| when the speech is over:", doing(at)); shortcut(KEY_V) if stuck == CTRL else lone(CTRL)          # the person works on
    t = time.time()
    while now != "IDLE" and time.time() - t < 40 and entries() == before: time.sleep(0.3)
    time.sleep(2); shot(f"{name}-after"); trace(log_from(at)); new = entries()[len(before):]; say("the letter now:", repr(textedit_text())); say("new in History:", new)
    check(f"{name}: Rekounts does not record by itself", now == "IDLE" and not new, f"state {now}, History {new}")


def a_control(): experiment("A-control-lost-in-password-field", CTRL, let_go_in_a_password_field)
def a_command(): experiment("A-command-lost-in-password-field", CMD, let_go_in_a_password_field)
def a_compare(): experiment("A-comparison-normal-release", CTRL, let_go_normally)


def can_lock():
    me, ok = "runner", lambda: sh(f"dscl . -authonly runner {PASSWORD}", show=False)[0] == 0
    for how in (f"sudo dscl . -passwd /Users/{me} {PASSWORD}", f"sudo sysadminctl -adminUser {ADMIN} -adminPassword {PASSWORD} -resetPasswordFor {me} -newPassword {PASSWORD}",
                f"sudo dscl . -delete /Users/{me} AuthenticationAuthority; sudo dscl . -delete /Users/{me} ShadowHashData; sudo dscl . -passwd /Users/{me} {PASSWORD}"):
        sh(how)
        if ok(): break
    say("the signed-in user of this machine has our password:", ok()); quit_app()
    for by_keys in (True, False):
        BY_KEYS[0] = by_keys; press_the_lock_keys(); t = time.time()
        while time.time() - t < 3 and not locked(): time.sleep(0.02)
        took = time.time() - t; key(CMD, False, F_CTRL); key(CTRL, False, 0); say("locked by", "Control+Command+Q:" if by_keys else "macOS's own lock function:", locked(), f"after {took:.2f} s")
        if locked(): break
    time.sleep(2); shot("locked"); global LOCKS; LOCKS = check("the Mac can be locked and unlocked in this test", locked() and unlock())


def lock_test(name, stuck, gap):
    if LOCKS: experiment(name, stuck, lock_and_let_go(gap))


def b_control_03(): lock_test("B-lock-control-up-0.3s-later", CTRL, 0.3)
def b_control_08(): lock_test("B-lock-control-up-0.8s-later", CTRL, 0.8)
def b_control_01(): lock_test("B-lock-control-up-0.1s-later", CTRL, 0.1)
def b_command_03(): lock_test("B-lock-command-up-0.3s-later", CMD, 0.3)


# --- C ----------------------------------------------------------------------------------------------
def plain_lock(name, hold):
    """A plain Control+Command+Q while somebody is talking; both keys come up together."""
    if not LOCKS: return
    fresh(name); before, at, n = entries(), log_size(), len(watcher()); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.5)
    press_the_lock_keys(); time.sleep(hold); key(CMD, False, F_CTRL); time.sleep(0.03); key(CTRL, False, 0); time.sleep(2); say("locked:", locked(), "| Rekounts:", doing(at), "| another key watcher saw:", seen_since(n))
    p.wait(); time.sleep(1); say("when the speech is over Rekounts is:", doing(at)); time.sleep(6); unlock(); time.sleep(1.5); shot(f"{name}-after"); trace(log_from(at)); new = entries()[len(before):]
    say("the letter now:", repr(textedit_text())); say("new in History:", new); check(f"{name}: nothing is typed or kept", not new and textedit_text() == LETTER, f"History {new}")


def c_quick(): plain_lock("C-plain-lock-quick", 0.05)
def c_slow(): plain_lock("C-plain-lock-keys-held-longer", 0.8)


def ready():
    install(NEW, "new"); sh(["shasum", "-a", "256", str(NEW)], show=True); grant(BID, THREE, requirement()[1]); launch(); all_allowed("everything is allowed")


LOCKS = False
if __name__ == "__main__":
    for s in (machine, microphone, prepare, ready, a_control, a_command, a_compare, can_lock, b_control_03, c_quick, b_command_03, b_control_08, c_slow, b_control_01):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    if DATA.joinpath("logs/rekounts.log").exists(): (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x))
    finish()
