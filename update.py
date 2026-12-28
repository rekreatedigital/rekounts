"""Updating the Mac preview: what happens to the permissions, and what must the user do? Throwaway check.

Everything is allowed the way a person does it: Rekounts' own window, macOS's own questions, System Settings.
"""
import plistlib, struct

from mac import *

NEW, OLD = next(Path("new").glob("*.dmg")).resolve(), next(Path("old").glob("*.dmg")).resolve()
END = T0 + 7 * 60
PANES = {"Input Monitoring": "Privacy_ListenEvent", "Accessibility": "Privacy_Accessibility", "Microphone": "Privacy_Microphone"}
PASSWORD = "throwaway-Mac-1"          # of this test machine, which is deleted afterwards
SHORT = dict(secs=5, expect=("fellow", "americans"), wait=45)
ADMIN = "tester"
CHOICE = ["Later"]          # the answer when System Settings says "until it is quit"
ASKED = []                  # every time macOS wanted the password
SAYS = {"Input Monitoring": "monitor input", "Accessibility": "control your computer", "Microphone": "access your microphone"}
SERVICE = {"Input Monitoring": "kTCCServiceListenEvent", "Accessibility": "kTCCServiceAccessibility", "Microphone": "kTCCServiceMicrophone"}


def prepare():
    # Privacy switches ask for an administrator. This machine is ours for some minutes: give it one more, with a known password.
    sh(f"sudo sysadminctl -addUser {ADMIN} -fullName Tester -password {PASSWORD} -admin 2>&1 | tail -n 2"); sh(f"dscl . -authonly {ADMIN} {PASSWORD}")
    subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def hardware_click():
    """A click from the mouse driver, not from a program: which modifier keys does macOS think are held?"""
    k, me = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit"), ctypes.CDLL(None)
    u32 = ctypes.c_uint32
    class Pt(ctypes.Structure): _fields_ = [("x", ctypes.c_int16), ("y", ctypes.c_int16)]
    k.IOServiceMatching.restype = ctypes.c_void_p; k.IOServiceGetMatchingService.argtypes = [u32, ctypes.c_void_p]; k.IOServiceGetMatchingService.restype = u32
    k.IOHIDPostEvent.argtypes = [u32, u32, Pt, ctypes.c_void_p, u32, u32, u32]
    conn = u32(); opened = k.IOServiceOpen(k.IOServiceGetMatchingService(0, k.IOServiceMatching(b"IOHIDSystem")), u32.in_dll(me, "mach_task_self_"), 1, ctypes.byref(conn))
    data = (ctypes.c_ubyte * 64)(); data[4] = 1
    sent = [k.IOHIDPostEvent(conn, kind, Pt(400, 400), data, 2, 0, 2) for kind in (1, 2)]; time.sleep(0.5)
    lines = [x for x in (OUT / "events.log").read_text().splitlines() if "mouse" in x]
    return f"opened={opened:#x} sent={sent} seen={lines[-2:]}"


# --- using the windows ----------------------------------------------------------------------------
def press(el): return AX.AXUIElementPerformAction(el, "AXPress")


def click(el):
    _, p = AX.AXValueGetValue(attr(el, "AXPosition"), AX.kAXValueCGPointType, None); _, s = AX.AXValueGetValue(attr(el, "AXSize"), AX.kAXValueCGSizeType, None)
    at = (p.x + s.width / 2, p.y + s.height / 2)
    for kind in (Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        e = Quartz.CGEventCreateMouseEvent(SRC, kind, at, 0); Quartz.CGEventSetFlags(e, 0); Quartz.CGEventPost(Quartz.kCGHIDEventTap, e); time.sleep(0.1)


def everything(name):
    el = app_element(name)
    if el is None: return
    for w in attr(el, "AXWindows") or []:
        for _, e, _ in tree(w): yield e


def button(name, titles):
    for e in everything(name):
        if attr(e, "AXRole") == "AXButton":
            t = attr(e, "AXTitle") or attr(e, "AXDescription")
            if t in titles: press(e); return t


def sheet():
    """The question System Settings is asking right now, if any."""
    el = app_element("System Settings")
    for w in (attr(el, "AXWindows") or []) if el is not None else []:
        for c in attr(w, "AXChildren") or []:
            if attr(c, "AXRole") == "AXSheet": return c


def answer_sheet(tag):
    s = sheet()
    if s is None: return False
    parts = [e for _, e, _ in tree(s)]
    buttons = {attr(e, "AXTitle"): e for e in parts if attr(e, "AXRole") == "AXButton" and attr(e, "AXTitle")}
    fields = [e for e in parts if attr(e, "AXRole") == "AXTextField"]; texts = [attr(e, "AXValue") for e in parts if attr(e, "AXRole") == "AXStaticText"]
    if "Open" in buttons and "Cancel" in buttons: return False          # the file chooser
    if any(attr(e, "AXSubrole") == "AXSecureTextField" for e in fields):
        if not attr(fields[-1], "AXEnabled"): return True          # it is still checking the password
        for e, v in ((fields[0], ADMIN), (fields[-1], PASSWORD)):
            AX.AXUIElementSetAttributeValue(e, "AXFocused", True); AX.AXUIElementSetAttributeValue(e, "AXValue", v); time.sleep(0.2)
        go = next((buttons[b] for b in ("Modify Settings", "OK", "Unlock") if b in buttons), None)
        say("System Settings asks for an administrator:", texts[1:], "-> typed name and password"); ASKED.append(tag); press(go) if go is not None else None
    else:
        shot(f"{tag}-sheet"); go = next((b for b in (CHOICE[0], "Later", "OK") if b in buttons), None); at = log_size()
        say("System Settings says:", texts, "| buttons:", list(buttons), "-> pressed", go); press(buttons[go]) if go else None
        if go == "Quit & Reopen":
            t = time.time()
            while time.time() - t < 60 and "Rekounts started" not in log_from(at): time.sleep(0.5)
            say("Rekounts came back by itself:", "Rekounts started" in log_from(at), f"after {time.time() - t:.0f} s"); time.sleep(2)
    time.sleep(0.8); return True


def remembered(which):
    """What macOS has written down: allowed or not, and for which build."""
    db = USER_DB if which == "Microphone" else SYS_DB
    _, out = tcc(db, f"SELECT auth_value||'|'||ifnull(hex(csreq),'') FROM access WHERE client='{BID}' AND service='{SERVICE[which]}'")
    a, _, req = out.strip().partition("|")
    if not a: return "nothing"
    return {"2": "on", "0": "off"}.get(a, a) + (" for THIS build" if req.lower() == requirement()[1].lower() else " for ANOTHER build")


def pane(which):
    """Open one privacy list and wait until exactly that list is on the screen."""
    for _ in range(2):
        sh(["open", f"x-apple.systempreferences:com.apple.preference.security?{PANES[which]}"], show=False)
        for _ in range(20):
            time.sleep(0.3)
            if answer_sheet("late"): continue
            if any(attr(e, "AXRole") == "AXStaticText" and SAYS[which] in str(attr(e, "AXValue")) for e in everything("System Settings")): time.sleep(0.6); return
    shot(f"no-{which}-list"); say("System Settings did not turn to", which)


def showing():
    """Which privacy list is on the screen?"""
    t = " ".join(str(attr(e, "AXValue")) for e in everything("System Settings") if attr(e, "AXRole") == "AXStaticText")
    return next((w for w, s in SAYS.items() if s in t), None)


def row(name="Rekounts"):
    text = None
    for e in everything("System Settings"):
        r = attr(e, "AXRole")
        if r == "AXStaticText" and attr(e, "AXValue") == name: text = e
        elif text is not None and r == "AXCheckBox": return text, e
    return None, None


def is_on(s): return None if s is None else str(attr(s, "AXValue")) == "1"


def switch(which, on, tag):
    if showing() != which: pane(which)
    _, s = row(); want = "on" if on else "off"
    if s is None: shot(f"{tag}-{which}-no-row"); say(which, "-> Rekounts is not in the list"); return None
    if is_on(s) == on: say(which, "-> already looks", want, "| macOS remembers:", remembered(which)); return True
    press(s); t = time.time(); tried = False
    while time.time() - t < 16:
        time.sleep(0.4)
        if answer_sheet(f"{tag}-{which}"): continue
        now = remembered(which)
        if now.startswith(want): say(which, "-> switched", want, f"after {time.time() - t:.1f} s | macOS remembers:", now); time.sleep(0.6); answer_sheet(f"{tag}-{which}"); return True
        if not tried and time.time() - t > 6: tried = True; say("pressing did nothing, clicking with the mouse"); click(row()[1])
    shot(f"{tag}-{which}-stuck"); dump("System Settings", f"{tag}-{which}-stuck"); say(which, "-> the switch did not move | macOS remembers:", remembered(which)); return False


def state():
    """What Rekounts itself says about its three permissions."""
    t = dump("Rekounts", "state")
    return {n: t[t.index(n) + 1] for n in PANES if n in t} or "no setup window, so nothing was missing at start"


def allow(which):
    found = False
    for e in everything("Rekounts"):
        r = attr(e, "AXRole")
        if r == "AXStaticText" and attr(e, "AXValue") == which: found = True
        elif found and r == "AXButton" and str(attr(e, "AXTitle")).startswith("Allow"):
            say(f"Rekounts: pressing Allow... next to {which} (enabled: {attr(e, 'AXEnabled')})"); press(e); return
    say("Rekounts: no Allow button for", which)


def question(tag):
    seen = {who: dump(who, f"{tag}-{who}") for who in ("universalAccessAuthWarn", "UserNotificationCenter", "SecurityAgent") if pid_of(who)}
    seen = {k: v for k, v in seen.items() if v}
    if seen: shot(tag); say("macOS asks:", seen)
    return seen


def by_hand(tag):
    """In Rekounts' own window, from top to bottom: Allow..., answer macOS, move the switch."""
    say("Rekounts says:", state())
    for which in ("Input Monitoring", "Accessibility", "Microphone"):
        allow(which); time.sleep(2.5); q = question(f"{tag}-{which}"); say(f"after Allow... for {which}: macOS asks", "a question" if q else "NOTHING")
        if which == "Microphone": say("answered:", button("UserNotificationCenter", ("Allow", "OK"))); time.sleep(1); continue
        say("answered:", button("universalAccessAuthWarn", ("Open System Settings",)))
        for _ in range(12):
            time.sleep(0.5)
            if showing() == which: break
        t, s = row(); say("System Settings by itself shows:", showing(), "| Rekounts is in the list:", t is not None, "| on:", is_on(s)); switch(which, True, tag)
    time.sleep(1.5); say("Rekounts now says:", state()); shot(f"{tag}-all-allowed"); grants("remembered:")


def quit_by_button():
    """The button 'Quit Rekounts' in its Permissions window."""
    pressed = button("Rekounts", ("Quit Rekounts",))
    for _ in range(30):
        if not pid_of("Rekounts"): return say("pressed", pressed, "-> Rekounts is gone")
        time.sleep(0.3)
    say("Rekounts is still running after", pressed); quit_app()


def all_allowed(what):
    s = state(); say("macOS remembers:", {n: remembered(n) for n in PANES}); return check(what, isinstance(s, str) or all(v == "Allowed" for v in s.values()), s)


# --- the story ------------------------------------------------------------------------------------
def old_version_allowed_by_hand():
    install(OLD, "old"); sh(["tccutil", "reset", "All", BID]); launch(); shot("old-first-start"); question("old-first-start")
    by_hand("old"); quit_app(); launch(); all_allowed("old version: allowed by hand, everything counts after reopening"); shot("old-reopened")
    dictate("old-by-hand", **SHORT)
    global stale; stale = requirement()[1]


def replaced_by_the_new_one():
    quit_app(); install(NEW, "new"); grants("after replacing:"); launch(); shot("replaced"); question("replaced")
    say("after the update Rekounts says:", state())
    for which in PANES: pane(which); say("System Settings,", which, "-> Rekounts is shown as on:", is_on(row()[1]), "| macOS remembers:", remembered(which))
    shot("replaced-settings")


def way_1_off_and_on():
    for which in PANES: switch(which, False, "way1"); switch(which, True, "way1"); time.sleep(1); shot(f"way1-{which}"); say("Rekounts says:", state())
    grants("after off and on:"); quit_app(); launch(); all_allowed("way 1: switching off and on again is enough"); question("way1")
    dictate("way1-off-and-on", **SHORT)


def make_stale():
    """Back to the moment right after an update: macOS remembers the old version."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, stale); launch(); say("Rekounts says:", state())


def way_2_only_allow():
    make_stale(); by_hand("way2"); quit_app(); launch(); all_allowed("way 2: Allow... in Rekounts plus the switch is enough"); question("way2-after")


def minus(which, tag):
    pane(which); t, _ = row()
    if t is None: return say(which, "-> Rekounts is not in the list")
    n = len(ASKED); click(t); time.sleep(0.6); shot(f"{tag}-{which}-selected"); pressed = button("System Settings", ("Remove",))
    for _ in range(14):
        time.sleep(0.4)
        if not answer_sheet(f"{tag}-{which}") and row()[0] is None: break
    say(which, "-> pressed", pressed, "| still in the list:", row()[0] is not None, "| password asked:", len(ASKED) > n, "| macOS remembers:", remembered(which)); shot(f"{tag}-{which}-removed")


def stroke(code, flags=0): key(code, True, flags); time.sleep(0.05); key(code, False, flags); time.sleep(0.05)


def type_text(text):
    for ch in text:
        for down in (True, False):
            e = Quartz.CGEventCreateKeyboardEvent(SRC, 0, down); Quartz.CGEventSetFlags(e, 0); Quartz.CGEventKeyboardSetUnicodeString(e, 1, ch); Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.02)


def plus(which, tag):
    """The + button: choose Rekounts from Applications."""
    say(which, "-> pressed", button("System Settings", ("Add",)))
    for _ in range(16):
        time.sleep(0.5)
        if not answer_sheet(f"{tag}-{which}") and any(attr(e, "AXRole") == "AXButton" and attr(e, "AXTitle") == "Open" for e in everything("System Settings")): break
    else: shot(f"{tag}-{which}-no-chooser"); dump("System Settings", f"{tag}-{which}-no-chooser"); say("no file chooser seen; typing anyway")
    stroke(5, 0x100000 | 0x20000); time.sleep(1.2); type_text(APP); time.sleep(1.0); shot(f"{tag}-{which}-typed"); stroke(36); time.sleep(1.2); shot(f"{tag}-{which}-chosen")
    if not button("System Settings", ("Open",)): stroke(36)
    key(56, True, 0x20002); key(56, False, 0)          # leave no Command key behind
    for _ in range(16):
        time.sleep(0.4)
        if not answer_sheet(f"{tag}-{which}") and remembered(which).startswith("on"): break
    time.sleep(0.8); answer_sheet(f"{tag}-{which}"); shot(f"{tag}-{which}-added"); say(which, "-> added with +, shown as on:", is_on(row()[1]), "| macOS remembers:", remembered(which))


def way_3_minus():
    make_stale()
    for which in ("Input Monitoring", "Accessibility"):
        pane(which); t, _ = row()
        if t is None: say("no row"); continue
        click(t); time.sleep(0.7); shot(f"way3-{which}-selected"); say("pressed", button("System Settings", ("Remove",)))
        for _ in range(12):
            time.sleep(0.5)
            if not answer_sheet(f"way3-{which}") and row()[0] is None: break
        say(which, "-> still in the list:", row()[0] is not None, "| macOS remembers:", remembered(which))
    grants("after removing:"); by_hand("way3"); quit_app(); launch(); all_allowed("way 3: remove with minus, then Allow... in Rekounts, is enough")


# --- could an update simply keep its permissions? --------------------------------------------------
def better_icon(app):
    """The two smallest pictures are stored in a form macOS shows as noise. Leave them out."""
    p = Path(app) / "Contents/Resources" / plistlib.loads((Path(app) / "Contents/Info.plist").read_bytes())["CFBundleIconFile"]
    b, i, keep = p.read_bytes(), 8, b""
    while i < len(b):
        n = struct.unpack(">I", b[i + 4:i + 8])[0]
        if b[i:i + 4] not in (b"icp4", b"icp5"): keep += b[i:i + n]
        i += n
    p.write_bytes(b"icns" + struct.pack(">I", len(keep) + 8) + keep)


def install_with_lasting_name(dmg, tag):
    """The same app, signed again without a certificate, but with a name that does not change from build to build."""
    install(dmg, tag); better_icon(APP)
    sh(["codesign", "--force", "--sign", "-", "-r", f'=designated => identifier "{BID}"', APP]); sh(["codesign", "--verify", "--deep", "--strict", "--verbose=1", APP])
    sh(f"codesign -d -r- -vvv {APP} 2>&1 | grep -E 'CDHash|designated|Signature'")


def lasting_name():
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID])
    install_with_lasting_name(OLD, "lasting-1"); launch(); by_hand("lasting"); quit_app(); launch(); all_allowed("lasting name: first version allowed by hand"); pane("Accessibility"); shot("icon-in-settings")
    quit_app(); install_with_lasting_name(NEW, "lasting-2"); grants("remembered:"); launch(); question("lasting-after-update")
    all_allowed("lasting name: the update KEEPS its permissions"); dictate("lasting-updated", **SHORT)


def after_the_paste():
    """In TextEdit, right after a dictation: is a normal click still a normal click?"""
    first = hardware_click(); say("first click after dictating:", first)
    key(56, True, 0x20002); time.sleep(0.05); key(56, False, 0); time.sleep(0.2)
    second = hardware_click(); say("click after touching a key (for comparison):", second)
    sh(f"tail -n 25 {OUT}/events.log; pgrep -x Rekounts")


if __name__ == "__main__":
    for s in (machine, microphone, prepare, old_version_allowed_by_hand, after_the_paste, replaced_by_the_new_one, way_1_off_and_on, way_3_minus, lasting_name, way_2_only_allow):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    finish()
