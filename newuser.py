"""A new user on a Mac: real mouse clicks, and only what can be seen on the screen. Then the rest of the checks. Throwaway."""
from mac import *
from update import *

END = T0 + 6.5 * 60
KEYSTROKES, CONTROL = "Keystroke Receiving", "Accessibility Access"


def windows():
    """Every normal window on the screen, front to back: (program, title, x, y, width, height)."""
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0):
        b = w["kCGWindowBounds"]
        if w["kCGWindowLayer"] not in (20, 24, 25) and w["kCGWindowLayer"] >= 0 and b["Width"] > 200 and b["Height"] > 100: out.append((str(w.get("kCGWindowOwnerName")), str(w.get("kCGWindowName") or ""), int(b["X"]), int(b["Y"]), int(b["Width"]), int(b["Height"])))
    return out


def visible(owner, title=""):
    ws = windows(); i = next((i for i, w in enumerate(ws) if w[0] == owner and title in w[1]), None)
    if i is None: return "not on the screen"
    x, y, w, h = ws[i][2:]; cx, cy = x + w / 2, y + h / 2
    over = [a[0] for a in ws[:i] if a[2] <= cx <= a[2] + a[4] and a[3] <= cy <= a[3] + a[5]]
    return f"HIDDEN behind {over}" if over else "visible"


def click_in(which, title):
    """Bring Rekounts to the front like a person would, then click a button in the row of one permission."""
    AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid_of("Rekounts")).activateWithOptions_(3)
    for w in attr(app_element("Rekounts"), "AXWindows") or []: AX.AXUIElementPerformAction(w, "AXRaise")
    time.sleep(0.8); found = False
    for e in everything("Rekounts"):
        r = attr(e, "AXRole")
        if r == "AXStaticText" and attr(e, "AXValue") == which: found = True
        elif found and r == "AXButton" and str(attr(e, "AXTitle")).startswith(title): click(e); say(f"clicked '{attr(e, 'AXTitle')}' next to {which}"); return
    say(f"no '{title}' button next to {which}")


def answer(window, title):
    el = app_element("universalAccessAuthWarn")
    for w in (attr(el, "AXWindows") or []) if el is not None else []:
        if attr(w, "AXTitle") == window:
            for _, e, _ in tree(w):
                if attr(e, "AXRole") == "AXButton" and attr(e, "AXTitle") == title: press(e); return title


def new_user():
    install(NEW, "new"); sh(["shasum", "-a", "256", str(NEW)]); launch(); shot("opened"); say("windows, front to back:", windows())
    say("macOS's own Input Monitoring question is", visible("universalAccessAuthWarn", KEYSTROKES))
    click_in("Input Monitoring", "Allow"); time.sleep(2.5); shot("clicked-Allow-for-input-monitoring"); say("after Allow... the question is", visible("universalAccessAuthWarn", KEYSTROKES)); say("windows, front to back:", windows())
    click_in("Input Monitoring", "Open Settings"); time.sleep(5); shot("clicked-Open-Settings"); t, s = row()
    say("System Settings is", visible("System Settings"), "| it shows:", showing(), "| Rekounts is in the list:", t is not None, "| on:", is_on(s))
    CHOICE[0] = "Quit & Reopen"; switch("Input Monitoring", True, "new"); shot("back-after-Quit-and-Reopen"); say("Rekounts says:", state(), "| its window is", visible("Rekounts", "Set up"))
    click_in("Accessibility", "Allow"); time.sleep(2.5); shot("clicked-Allow-for-accessibility"); say("the Accessibility question is", visible("universalAccessAuthWarn", CONTROL))
    say("answered:", answer(CONTROL, "Open System Settings")); time.sleep(3); say("System Settings shows:", showing()); switch("Accessibility", True, "new")
    click_in("Microphone", "Allow"); time.sleep(2.5); shot("clicked-Allow-for-microphone"); say("the microphone question is", visible("UserNotificationCenter")); say("answered:", button("UserNotificationCenter", ("Allow",))); time.sleep(1.5)
    say("Rekounts says:", state()); shot("all-done"); say("left on the screen:", windows())
    if not pid_of("Rekounts"): say("Rekounts is not running")
    quit_by_button(); launch(); all_allowed("new user, only visible things clicked: everything counts"); dictate("new-user-first-dictation")


def only_two(tag):
    """Allow Accessibility and the microphone, never touch Input Monitoring."""
    for which in ("Accessibility", "Microphone"):
        allow(which); time.sleep(2.5); question(f"{tag}-{which}")
        if which == "Microphone": say("answered:", button("UserNotificationCenter", ("Allow",))); time.sleep(1.5)
        else: say("answered:", answer(CONTROL, "Open System Settings")); time.sleep(3); switch(which, True, tag)
    quit_by_button(); launch(); all_allowed(f"{tag}: Rekounts says nothing is missing"); shot(f"{tag}-reopened"); dictate(f"{tag}-dictation", **SHORT)


def update_with_two_permissions():
    """The shortest update: take Rekounts out of Accessibility only; the old Input Monitoring entry stays and looks on."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); install(OLD, "old"); stale = requirement()[1]; install(NEW, "new"); grant(BID, THREE, stale)
    minus("Accessibility", "two"); launch(); shot("two-opened"); say("Rekounts says:", state()); only_two("update-two")


def fresh_with_two_permissions():
    """A new Mac, and Input Monitoring is never allowed."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID]); launch(); only_two("fresh-two")


if __name__ == "__main__":
    import cert, e2e
    apple_silicon = os.uname().machine == "arm64"
    more = (fresh_with_two_permissions, e2e.nano, cert.sign_both, cert.first_version, cert.updated_version, cert.fake_app) if apple_silicon else (e2e.icon, e2e.downloaded_with_a_browser)
    for s in (machine, microphone, prepare, new_user, after_the_paste, update_with_two_permissions) + more:
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    finish()
