"""Updating the Mac preview: what happens to the permissions, and what must the user do? Throwaway check.

Everything is allowed the way a person does it: Rekounts' own window, macOS's own questions, System Settings.
"""
import plistlib, struct

from mac import *

NEW, OLD = next(Path("new").glob("*.dmg")).resolve(), next(Path("old").glob("*.dmg")).resolve()
END = T0 + 11.5 * 60
PANES = {"Input Monitoring": "Privacy_ListenEvent", "Accessibility": "Privacy_Accessibility", "Microphone": "Privacy_Microphone"}
PASSWORD = "throwaway-Mac-1"          # of this test machine, which is deleted afterwards
SHORT = dict(secs=5, expect=("fellow", "americans"))


def prepare():
    # Privacy switches ask for the login password. This machine is ours for ten minutes: give it one, and do not ask.
    sh(f"sudo dscl . -passwd /Users/runner {PASSWORD}"); sh(f"dscl . -authonly runner {PASSWORD}")
    for r in ("system.preferences", "system.preferences.security", "system.preferences.accessibility", "com.apple.tcc.util.admin"):
        sh(f"sudo security authorizationdb write {r} allow", show=False)
    subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")])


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


def asked_for_password():
    for who in ("SecurityAgent", "coreautha", "LocalAuthenticationRemoteService", "System Settings"):
        for e in everything(who):
            if attr(e, "AXSubrole") == "AXSecureTextField":
                shot("password-question"); AX.AXUIElementSetAttributeValue(e, "AXFocused", True); AX.AXUIElementSetAttributeValue(e, "AXValue", PASSWORD); time.sleep(0.3)
                say(who, "asks for the password; typed it and pressed", button(who, ("Modify Settings", "OK", "Unlock", "Allow", "Continue"))); return True


def pane(which):
    sh(["open", f"x-apple.systempreferences:com.apple.preference.security?{PANES[which]}"], show=False)
    for _ in range(30):
        time.sleep(0.3); el = app_element("System Settings")
        if el is not None and any(attr(e, "AXRole") == "AXStaticText" and attr(e, "AXValue") == which for w in attr(el, "AXWindows") or [] for e in (attr(w, "AXChildren") or [])): break
    time.sleep(1.2)


def row(name="Rekounts"):
    text = None
    for e in everything("System Settings"):
        r = attr(e, "AXRole")
        if r == "AXStaticText" and attr(e, "AXValue") == name: text = e
        elif text is not None and r == "AXCheckBox": return text, e
    return None, None


def is_on(s): return None if s is None else str(attr(s, "AXValue")) == "1"


def switch(which, on, tag):
    pane(which); _, s = row()
    if s is None: shot(f"{tag}-{which}-no-row"); say(which, "-> Rekounts is not in the list"); return None
    if is_on(s) == on: say(which, "-> is already", "on" if on else "off"); return True
    press(s); t = time.time(); tried = False
    while time.time() - t < 14:
        time.sleep(0.5); asked_for_password()
        sheet = [attr(e, "AXValue") for e in everything("System Settings") if attr(e, "AXRole") == "AXStaticText" and "until it is quit" in str(attr(e, "AXValue"))]
        if sheet: shot(f"{tag}-{which}-until-quit"); say("System Settings says:", sheet, "-> pressed", button("System Settings", ("Later", "Quit & Reopen")))
        _, s = row()
        if is_on(s) == on: say(which, "-> switched", "on" if on else "off", f"after {time.time() - t:.1f} s"); return True
        if not tried and time.time() - t > 4 and s is not None: tried = True; say("pressing did nothing, clicking with the mouse"); click(s)
    shot(f"{tag}-{which}-stuck"); dump("System Settings", f"{tag}-{which}-stuck"); say(which, "-> the switch did not move"); return False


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
    """Allow... in Rekounts, answer macOS, move the switch: what our own instructions say."""
    say("Rekounts says:", state())
    allow("Microphone"); time.sleep(2.5); question(f"{tag}-mic"); say("answered:", button("UserNotificationCenter", ("Allow", "OK"))); time.sleep(1)
    for which in ("Input Monitoring", "Accessibility"):
        allow(which); time.sleep(2.5); question(f"{tag}-{which}"); say("answered:", button("universalAccessAuthWarn", ("Open System Settings",))); time.sleep(2)
        switch(which, True, tag)
    time.sleep(1.5); say("Rekounts now says:", state()); grants("remembered:")


def all_allowed(what):
    s = state(); return check(what, isinstance(s, str) or all(v == "Allowed" for v in s.values()), s)


# --- the story ------------------------------------------------------------------------------------
def old_version_allowed_by_hand():
    install(OLD, "old"); sh(["tccutil", "reset", "All", BID]); launch(); shot("old-first-start"); question("old-first-start")
    by_hand("old"); quit_app(); launch(); all_allowed("old version: allowed by hand, everything counts after reopening"); shot("old-reopened")
    dictate("old-by-hand", **SHORT)
    global stale; stale = requirement()[1]


def replaced_by_the_new_one():
    quit_app(); install(NEW, "new"); grants("after replacing:"); launch(); shot("replaced"); question("replaced")
    say("after the update Rekounts says:", state())
    for which in PANES: pane(which); say("System Settings,", which, "-> Rekounts is shown as on:", is_on(row()[1]))
    dictate("right-after-the-update", wait=8, nothing=True, **SHORT)


def way_1_off_and_on():
    for which in PANES: switch(which, False, "way1"); switch(which, True, "way1"); time.sleep(1); say("Rekounts says:", state())
    grants("after off and on:"); quit_app(); launch(); all_allowed("way 1: switching off and on again is enough"); question("way1")
    dictate("way1-off-and-on", **SHORT)


def make_stale():
    """Back to the moment right after an update: macOS remembers the old version."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, stale); launch(); say("Rekounts says:", state())


def way_2_only_allow():
    make_stale(); by_hand("way2"); quit_app(); launch(); all_allowed("way 2: Allow... in Rekounts plus the switch is enough"); question("way2-after")


def way_3_minus():
    make_stale()
    for which in ("Input Monitoring", "Accessibility"):
        pane(which); t, _ = row()
        if t is None: say("no row"); continue
        click(t); time.sleep(0.7); shot(f"way3-{which}-selected"); say("pressed", button("System Settings", ("Remove",))); time.sleep(1.5); asked_for_password(); time.sleep(1)
        say(which, "-> still in the list:", row()[0] is not None)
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


for s in (machine, microphone, prepare, old_version_allowed_by_hand, after_the_paste, replaced_by_the_new_one, way_1_off_and_on, way_2_only_allow, way_3_minus, lasting_name):
    if time.time() < END: step(s)
    else: results.append((False, f"{s.__name__} not reached in time", ""))
finish()
