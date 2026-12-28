"""Walks through the published guide (INSTALL-MAC.md) like a new person and writes down every word and button that macOS shows. Throwaway check."""
import signal, uuid
import confirm, final, lost, lost2, newuser, suite, update as upd, upgrade
from confirm import *

HOME_DMG = Path.home() / "Downloads" / NEW.name          # both versions have the same file name, as in the releases
VOLUME = "Rekounts Preview"
ASKERS = ("CoreServicesUIAgent", "universalAccessAuthWarn", "UserNotificationCenter", "SecurityAgent", "coreautha", "LocalAuthenticationRemoteService")
PROGRAMS = {"TextEdit", "Finder", "Dock", "Window Server", "Control Center", "Notification Center", "Spotlight", "Python", "python", "Terminal", "Wallpaper", "loginwindow", "Rekounts", "System Settings"}


class TooLong(BaseException): pass          # not an Exception: the helpers swallow those


def within(seconds, what, fn, *args):
    """If a page looks different here and my clicks do not fit, that must not eat the whole time."""
    def stop_it(*_): raise TooLong(f"no end after {seconds} s")
    signal.signal(signal.SIGALRM, stop_it); signal.alarm(seconds)
    try: return fn(*args)
    except TooLong as e: check(f"{what} ends in time", False, str(e))
    except Exception as e: check(f"{what} runs", False, f"{type(e).__name__}: {e}"); traceback.print_exc(file=sys.stdout)
    finally: signal.alarm(0)
    shot(f"{what}-stopped"); dump("System Settings", f"stopped-{what}"); return None


def showing():
    """Which privacy list is on the screen? By its sentence, or by the title of the window."""
    t = " ".join(str(attr(e, "AXValue")) for e in everything("System Settings") if attr(e, "AXRole") == "AXStaticText"); el = app_element("System Settings")
    return next((w for w, s in upd.SAYS.items() if s in t), None) or next((str(attr(w, "AXTitle")) for w in (attr(el, "AXWindows") or []) if str(attr(w, "AXTitle")) in PANES), None) if el is not None else None


def pane(which):
    """Open one privacy list and wait until it is on the screen."""
    for _ in range(2):
        sh(["open", f"x-apple.systempreferences:com.apple.preference.security?{PANES[which]}"], show=False)
        for _ in range(20):
            time.sleep(0.3)
            if upd.answer_sheet("late"): continue
            if showing() == which: time.sleep(0.6); return
    shot(f"no-{which}-list"); say("System Settings did not turn to", which)


for m in (upd, newuser, lost, lost2, final, upgrade, confirm, suite): m.showing = showing; m.pane = pane


# --- reading what is on the screen ------------------------------------------------------------------
def parts_of(win):
    texts, buttons, fields = [], {}, []
    for _, e, _ in tree(win):
        r = attr(e, "AXRole")
        if r == "AXStaticText" and str(attr(e, "AXValue") or "").strip(): texts.append(str(attr(e, "AXValue")).strip())
        elif r in ("AXButton", "AXMenuButton", "AXPopUpButton") and (attr(e, "AXTitle") or attr(e, "AXDescription")): buttons[str(attr(e, "AXTitle") or attr(e, "AXDescription"))] = e
        elif r == "AXTextField": fields.append(e)
    return texts, buttons, fields


def dialogs():
    """Every window that belongs to none of the normal programs: what does it say, which buttons does it have?"""
    out, there = [], {w[0] for w in windows()}
    for owner in dict.fromkeys([w[0] for w in windows()] + list(ASKERS)):
        if owner in PROGRAMS: continue
        el = app_element(owner); wins = (attr(el, "AXWindows") or []) if el is not None else []; out += [(owner, str(attr(w, "AXTitle") or ""), *parts_of(w)) for w in wins]
        if not wins and owner in there: out.append((owner, "cannot be read by my test", [], {}, []))
    return [d for d in out if d[2] or d[3] or d[4] or d[0] in there]


def a_question(d): return not any(t.startswith("Verifying") for t in d[2]) and any(b in d[3] for b in ("Done", "Move to Trash", "OK", "Open", "Open Anyway", "Allow", "Deny"))
def wants_password(d): return any(attr(f, "AXSubrole") == "AXSecureTextField" for f in d[4]) or (d[0] == "SecurityAgent" and not d[2])


def of_program(name, title=""):
    el = app_element(name); return [(name, str(attr(w, "AXTitle") or ""), *parts_of(w)) for w in (attr(el, "AXWindows") or []) if title in str(attr(w, "AXTitle") or "")] if el is not None else []


def note(tag, d):
    owner, title, texts, buttons, fields = d; shot(tag); say(f"ON THE SCREEN, by {owner}, window title {title!r}"); [print(f"      text   : {t!r}", flush=True) for t in texts[:30]]; print(f"      buttons: {list(buttons)[:20]}" + (f" | {len(fields)} text fields" if fields else ""), flush=True)


def same(d): return d[0], d[1], tuple(d[2]), tuple(d[3])


def wait_for(limit, ready):
    t = time.time()
    while time.time() - t < limit:
        x = ready()
        if x: return x
        time.sleep(0.4)
    return None


KEYS = dict(t=17, h=4, r=15, o=31, w=13, a=0, y=16, m=46, c=8, **{"-": 27, "1": 18})
WAYS = (("runner", "keys", "Return"), ("runner", "keys", "mouse click on OK"), ("runner", "keys", "OK pressed by script"), ("tester", "keys", "Return"), ("tester", "characters", "mouse click on OK"), ("tester", "filled in by script", "OK pressed by script"))
WATCH = OUT / "password-window.log"


def type_keys(text):
    """Key by key with its real key code, Shift held for a capital letter, as a keyboard does. A password field may look at the key and not at the character."""
    for ch in text:
        big = ch.isupper(); big and key(56, True, 0x20002); stroke(KEYS[ch.lower()], 0x20002 if big else 0); big and key(56, False, 0); time.sleep(0.03)


def typing_probe():
    """Control: do both ways of typing give the right characters in an ordinary text?"""
    for how, fn in (("keys", type_keys), ("characters", type_text)): suite.open_doc(f"typing-{how}"); time.sleep(1); fn(PASSWORD); time.sleep(1); check(f"test setup: typing with {how} gives the right characters", textedit_text() == PASSWORD, repr(textedit_text()))


def watch_password_window():
    """What macOS itself writes down about the password question."""
    want = " OR ".join(f'process == "{x}"' for x in ("coreautha", "coreauthd", "authd", "SecurityAgent", "authorizationhost", "syspolicyd")) + ' OR subsystem == "com.apple.LocalAuthentication" OR subsystem == "com.apple.Authorization" OR (process == "opendirectoryd" AND messageType == error)'
    subprocess.Popen(["sudo", "log", "stream", "--style", "compact", "--info", "--debug", "--predicate", want], stdout=open(WATCH, "ab"), stderr=subprocess.STDOUT); time.sleep(1.5)


def rights_asked(): return sorted(set(re.findall(r"right '([\w.-]+)'", WATCH.read_text(errors="replace") if WATCH.exists() else "")))


def type_password(d, tag):
    """Answer like the person at the Mac: the own name is there already, type the own password, Return. If that does not work: other ways, one after the other."""
    ASKED.append(tag); is_open = lambda: next((x for x in dialogs() if x[0] == d[0] and wants_password(x)), None)
    for n, (who, how, end) in enumerate(WAYS):
        now = is_open()
        if now is None: say(f"the password was accepted before try {n + 1}"); return True
        secure = [f for f in now[4] if attr(f, "AXSubrole") == "AXSecureTextField"]; others = [f for f in now[4] if attr(f, "AXSubrole") != "AXSecureTextField"]; ok = now[3].get("OK")
        if n == 0: say("the name field says:", [attr(f, "AXValue") for f in others], "| buttons:", list(now[3]))
        for f in others[:1]:
            if attr(f, "AXValue") != who: AX.AXUIElementSetAttributeValue(f, "AXFocused", True); time.sleep(0.2); AX.AXUIElementSetAttributeValue(f, "AXValue", who); time.sleep(0.3)
        if secure:
            click(secure[0]); time.sleep(0.4); stroke(0, 0x100000); stroke(51); time.sleep(0.2)
            if how == "keys": type_keys(PASSWORD)
            elif how == "characters": type_text(PASSWORD)
            else: AX.AXUIElementSetAttributeValue(secure[0], "AXValue", PASSWORD)
        time.sleep(0.5)
        if end == "Return" or ok is None: stroke(36)
        elif "click" in end: click(ok)
        else: press(ok)
        gone = wait_for(9, lambda: is_open() is None); say(f"password of {who}, {how}, {end}:", "ACCEPTED" if gone else "the window is still there"); shot(f"{tag}-password-try-{n + 1}")
        if gone: return True
    say("what macOS asked its password service for:", rights_asked()); return False


def close_questions():
    """So that one step that went wrong does not spoil all the others."""
    for d in dialogs():
        go = next((b for b in ("Cancel", "Done", "Deny", "Don’t Allow") if b in d[3]), None)
        if go: press(d[3][go]); time.sleep(0.5); any(same(x) == same(d) for x in dialogs()) and click(d[3][go]); say(f"closed a question of {d[0]} with {go}"); time.sleep(0.8)


TYPED, SHEET = set(), upd.answer_sheet


def answer_more(tag):
    """What System Settings asks in a sheet, and what macOS asks in a window of its own."""
    if SHEET(tag): return True
    for d in dialogs():
        if wants_password(d):
            if same(d) not in TYPED: TYPED.add(same(d)); time.sleep(0.8); note(f"{tag}-password", d); type_password(d, tag); time.sleep(1)
            return True
    return False


for m in (upd, newuser, lost, lost2, final, upgrade, confirm, suite): m.answer_sheet = answer_more


# --- the guide: Install and open ----------------------------------------------------------------------
def about():
    sh("sw_vers; uname -m; cat out/source.txt"); pb = AppKit.NSPasteboard.generalPasteboard(); say("may a program read the clipboard without asking (0 = default, 1 = asks, 2 = always, 3 = never):", pb.accessBehavior() if pb.respondsToSelector_("accessBehavior") else "no such rule here")


def own_password():
    """So that a password question can be answered like the owner of the Mac does."""
    users, me = "/var/db/dslocal/nodes/Default/users", os.environ.get("USER", "runner"); sh(f"sudo {sys.executable} same_password.py {users}/{ADMIN}.plist {users}/{me}.plist"); sh("sudo killall opendirectoryd", show=False); time.sleep(4); say("the signed-in user has our password:", sh(["dscl", ".", "-authonly", me, PASSWORD])[0] == 0)


def center(e):
    _, p = AX.AXValueGetValue(attr(e, "AXPosition"), AX.kAXValueCGPointType, None); _, s = AX.AXValueGetValue(attr(e, "AXSize"), AX.kAXValueCGSizeType, None); return p.x + s.width / 2, p.y + s.height / 2


def drag(a, b):
    def ev(kind, p): e = Quartz.CGEventCreateMouseEvent(SRC, kind, p, 0); Quartz.CGEventSetFlags(e, 0); Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
    ev(Quartz.kCGEventMouseMoved, a); time.sleep(0.3); ev(Quartz.kCGEventLeftMouseDown, a); time.sleep(0.5)
    for i in range(1, 41): ev(Quartz.kCGEventLeftMouseDragged, (a[0] + (b[0] - a[0]) * i / 40, a[1] + (b[1] - a[1]) * i / 40)); time.sleep(0.03)
    time.sleep(1.2); ev(Quartz.kCGEventLeftMouseUp, b)


def in_finder(name):
    """An icon in the window of the disk image: the picture, or else its name."""
    el = app_element("Finder"); wins = [w for w in (attr(el, "AXWindows") or []) if VOLUME in str(attr(w, "AXTitle"))]
    for roles, names in ((("AXImage", "AXIcon"), ("AXTitle", "AXDescription", "AXFilename")), (("AXStaticText", "AXTextField"), ("AXValue", "AXTitle"))):
        for w in wins:
            for _, e, _ in tree(w):
                if attr(e, "AXRole") in roles and any(str(attr(e, a) or "") in (name, name + ".app") for a in names) and attr(e, "AXPosition") is not None: return e


def bundle_ok(): return Path(APP).exists() and sh(f"codesign --verify --strict {APP}", show=False)[0] == 0


def finder_says(tag, known):
    """A question of the Finder, if there is one: note it and choose Replace."""
    for d in of_program("Finder"):
        if VOLUME in d[1] or not d[2] or len(d[2]) > 8 or same(d) in known: continue
        known.add(same(d)); note(tag, d)
        if "Replace" in d[3]: press(d[3]["Replace"]); say("pressed Replace"); return True
    return False


def open_and_drag(tag, dmg, again=False):
    """1. Open the downloaded .dmg file. Drag Rekounts.app onto Applications (and choose Replace). 2. Eject the disk image."""
    HOME_DMG.parent.mkdir(exist_ok=True); shutil.copy(dmg, HOME_DMG); sh(["xattr", "-w", "com.apple.quarantine", f"0083;{int(time.time()):x};Safari;{uuid.uuid4()}", str(HOME_DMG)]); before = requirement()[0] if again else None; t = time.time()
    subprocess.Popen(["open", str(HOME_DMG)]); seen = set(); got = None
    while time.time() - t < 60 and not got:
        for d in dialogs():
            if same(d) not in seen: seen.add(same(d)); note(f"{tag}-opening-the-dmg", d); go = next((b for b in ("Open", "Open Anyway", "Agree", "Skip") if b in d[3]), None); go and press(d[3][go]); say("pressed", go)
        got = in_finder("Rekounts") if app_element("Finder") is not None else None; time.sleep(0.5)
    shot(f"{tag}-the-disk-image"); dump("Finder", f"{tag}-finder"); target = in_finder("Applications"); say(f"after {time.time() - t:.0f} s the window shows:", [d[2] for d in of_program("Finder", VOLUME)], "| Rekounts:", got and center(got), "| Applications:", target and center(target)); ok = False
    if got and target:
        for a in attr(app_element("Finder"), "AXWindows") or []: VOLUME in str(attr(a, "AXTitle")) and AX.AXUIElementPerformAction(a, "AXRaise")
        AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid_of("Finder")).activateWithOptions_(3); time.sleep(0.8); drag(center(got), center(target)); known = set(); t = time.time(); asked = False
        while time.time() - t < 90 and not ok:
            time.sleep(0.7); asked = finder_says(f"{tag}-finder-asks", known) or asked; ok = bundle_ok() and (not again or (asked and requirement()[0] != before))
        shot(f"{tag}-after-the-drag"); again and check("guide, updating 2: Finder offers Replace", asked, asked)
    check(f"{tag}: dragging Rekounts.app onto Applications copies it", ok, f"{time.time() - t:.0f} s")
    if not ok: say("copying it without the Finder instead"); install(dmg, "by-script")
    q = sh(["xattr", "-p", "com.apple.quarantine", APP], show=False)[1]; say("the mark 'from the internet' on the app:", q)
    if "No such xattr" in q: sh(f"xattr -r -w com.apple.quarantine '0083;{int(time.time()):x};Safari;{uuid.uuid4()}' {APP}")
    sh(["hdiutil", "detach", "-force", f"/Volumes/{VOLUME}"], show=False); say("installed:", version(), requirement()[0])


def first_open(tag):
    """3. 'could not verify': Done, then System Settings, Privacy & Security, Open Anyway. Confirm. 4. Wait for the speech model."""
    at = log_size(); subprocess.Popen(["open", "-a", APP], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); t = time.time(); started = lambda: "Rekounts started" in log_from(at)
    def first():
        for d in dialogs():
            if a_question(d): return d
            if d[2] and d[2][0] not in waiting: waiting.append(d[2][0]); note(f"{tag}-while-waiting-{len(waiting)}", d); say(f"that is {time.time() - t:.0f} s after opening the app")
        return started() and "started"
    waiting = []; d = wait_for(240, first); say(f"after {time.time() - t:.0f} s")
    if d == "started": check(f"{tag}: macOS opened it without a question", True); return time.sleep(3)
    if d is None: shot(f"{tag}-nothing"); check(f"{tag}: macOS says something or opens the app", False, windows()); return clean_start()
    note(f"{tag}-first-open", d); check(f"{tag}, guide 3: the question offers Done and Move to Trash", {"Done", "Move to Trash"} <= set(d[3]), list(d[3])); go = next((x for x in ("Done", "OK") if x in d[3]), None); go and press(d[3][go]); say("pressed", go); time.sleep(1.5); b = None
    for page in ("com.apple.preference.security?Security", "com.apple.settings.PrivacySecurity.extension"):
        sh(["open", f"x-apple.systempreferences:{page}"], show=False); b = b or wait_for(20, lambda: next((e for e in everything("System Settings") if attr(e, "AXRole") == "AXButton" and "Open Anyway" in (attr(e, "AXTitle"), attr(e, "AXDescription"))), None))
        if b is not None: break
    time.sleep(1)
    s = of_program("System Settings"); texts = s[0][2] if s else []; i = next((i for i, x in enumerate(texts) if "Rekounts" in x), None); shot(f"{tag}-open-anyway"); dump("System Settings", f"{tag}-privacy"); say("System Settings, window title", s and s[0][1], "| near Rekounts it says:", texts[max(0, i - 4):i + 3] if i is not None else "nothing", "| pages in this list:", list(s[0][3])[:45] if s else None)
    if not check(f"{tag}, guide 3: Privacy & Security offers Open Anyway", b is not None): return clean_start()
    watch_password_window(); press(b); seen = {same(d)}; t = time.time(); steps = []; helped = False
    while time.time() - t < 330 and log_size() <= at:
        q = sheet()
        for d in dialogs() + ([("System Settings", "a sheet in its window", *parts_of(q))] if q is not None else []):
            if same(d) in seen: continue
            time.sleep(0.8); seen.add(same(d)); note(f"{tag}-after-open-anyway-{len(seen) - 1}", d); steps.append(list(d[3]) or d[0])
            if wants_password(d):
                if type_password(d, tag): say(f"password accepted {time.time() - t:.0f} s after Open Anyway")
                elif not helped:
                    helped = True; say("TEST FALLBACK: the password window does not take my typing; this test machine now allows it without a password"); [sh(["sudo", "security", "authorizationdb", "write", r, "allow"]) for r in rights_asked()]
                    close_questions(); seen = {x for x in seen if "Verifying" not in str(x) and "Open “" not in str(x)}; time.sleep(2); b = next((e for e in everything("System Settings") if attr(e, "AXRole") == "AXButton" and "Open Anyway" in (attr(e, "AXTitle"), attr(e, "AXDescription"))), None); b is not None and press(b); say("pressed Open Anyway again:", b is not None); break
            else: go = next((x for x in ("Open Anyway", "Open") if x in d[3]), None); go and press(d[3][go]); say("pressed", go)
        time.sleep(0.5)
    ok = wait_for(300, started); check(f"{tag}, guide 3 and 4: after Open Anyway the app starts by itself", bool(ok), f"questions on the way: {steps}, {time.time() - t:.0f} s in all"); time.sleep(3)
    if not ok: shot(f"{tag}-did-not-start"); clean_start()


def clean_start(): say("TEST FALLBACK: taking the mark 'from the internet' off"); close_questions(); quit_app(); sh(f"xattr -dr com.apple.quarantine {APP}"); launch()


def allow_all(tag):
    """5. In the Permissions window choose Allow... for Microphone, Accessibility, Input Monitoring; switch Rekounts on where macOS asks for it; 'Later' when it offers to quit and reopen."""
    CHOICE[0] = "Later"; s = of_program("Rekounts"); s and note(f"{tag}-permissions-window", s[0])
    for d in dialogs(): note(f"{tag}-already-there", d)
    for which in ROWS:
        for n in range(3):
            s = state()
            if not isinstance(s, dict) or s.get(which) == "Allowed" or counts(which): say(f"{which}: done" + ("" if n else " before it was its turn")); break
            old = {same(d) for d in dialogs()}; click_in(which, "Allow"); time.sleep(2.5); ds = dialogs(); new = [d for d in ds if same(d) not in old]
            if not ds: shot(f"{tag}-{which}-no-question"); say(f"{which}: macOS asks nothing"); time.sleep(1); counts(which) or say("still not allowed")
            for d in (new or ds)[:1]:
                note(f"{tag}-{which}-{n + 1}", d); go = next((b for b in d[3] if b in ("Allow", "OK") or "Settings" in b), None); press(d[3][go]) if go else None; say("pressed", go)
                if go and "Settings" in go:
                    words_ = " ".join([d[1], *d[2]]).lower(); want = "Input Monitoring" if "keystroke" in words_ or "monitor" in words_ else "Accessibility"; page = wait_for(12, lambda: showing() == want and want) or showing(); time.sleep(1); shot(f"{tag}-{which}-{n + 1}-settings"); s2 = of_program("System Settings"); say("System Settings turned to:", page, "| window title:", s2 and s2[0][1], "| Rekounts is in the list:", row()[0] is not None); page and switch(page, True, f"{tag}-{which}"); time.sleep(1)
            if which == "Input Monitoring" and not ds: say("the guide says: if nothing happens, carry on"); break
    time.sleep(1.2); say("Rekounts says:", state(), "| macOS remembers:", {n: remembered(n) for n in PANES}); shot(f"{tag}-done")


def reopen(tag): quit_by_button(); launch(); ok = all_allowed(f"{tag}, guide 6: after quitting and reopening nothing is missing"); ok or shot(f"{tag}-something-missing"); return ok


def by_script_if_needed():
    s = {n: remembered(n) for n in PANES}; ok = all(v == "on for THIS build" for v in s.values()); check("all three permissions given with visible clicks only", ok, s)
    if not ok: say("TEST FALLBACK: permissions set by script, my clicks did not get through"); quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, requirement()[1]); launch()


def settings_links():
    """Rekounts' own 'Open Settings' next to each permission: does it open the right page of this macOS?"""
    for which in ROWS: click_in(which, "Open Settings"); time.sleep(3.5); s = of_program("System Settings"); check(f"Open Settings next to {which} opens the right page", bool(s) and s[0][1] == which, s and s[0][1]); shot(f"open-settings-{which}")
    sh("killall 'System Settings'", show=False)


def menu_icon(tag, choose=None):
    """The guide says: menu-bar icon. Is it there, and what is in its menu?"""
    el = app_element("Rekounts"); bar = attr(el, "AXExtrasMenuBar") if el is not None else None; items = (attr(bar, "AXChildren") or []) if bar is not None else []
    if not check(f"{tag}: Rekounts has its icon in the menu bar", bool(items), len(items)): return shot(f"{tag}-no-icon")
    say("the icon is at", center(items[0]), "on a screen of", (Quartz.CGDisplayPixelsWide(Quartz.CGMainDisplayID()), Quartz.CGDisplayPixelsHigh(Quartz.CGMainDisplayID()))); click(items[0]); time.sleep(1.2); shot(f"{tag}-menu"); entries_ = {}
    for _, e, _ in tree(items[0]):
        if attr(e, "AXRole") == "AXMenuItem" and attr(e, "AXTitle"): entries_[str(attr(e, "AXTitle"))] = e
    say("its menu:", list(entries_)); go = next((x for x in entries_ if choose and x.startswith(choose)), None)
    if go: click(entries_[go]); wait_for(10, lambda: not pid_of("Rekounts")); say(f"chose {go!r}, Rekounts still runs:", bool(pid_of("Rekounts")))
    else: stroke(53)
    time.sleep(0.5)


# --- the parts ----------------------------------------------------------------------------------------
def usable(tag):
    """Do newly started programs get their windows here at all? Checked with Apple's own programs before anything is said about ours."""
    ok = {}
    for name in ("TextEdit", "System Settings"):
        t = time.time(); sh(["open", "-a", name] + ([str(OUT / f"probe-{tag}.txt")] if name == "TextEdit" else []), timeout=30); w = wait_for(45, lambda: of_program(name)); ok[name] = bool(w); say(f"{name}: window after {time.time() - t:.0f} s:" if w else f"{name}: NO window after 45 s", [x[1] for x in w or []])
    shot(f"probe-{tag}"); return all(ok.values())


def why_not():
    sh("uptime; ps -Ao pid,pcpu,state,time,comm -r | head -14"); sh("ps -Ao pid,pcpu,state,time,comm | grep -i -E 'iconservices|WindowServer|opendirectoryd|cfprefsd|lsd$' "); sh("system_profiler SPDisplaysDataType 2>/dev/null | head -24", timeout=40)
    for name in ("TextEdit", "System Settings"):
        pid = pid_of(name)
        if pid: sh(["sample", str(pid), "2", "-file", str(OUT / f"sample-{name.replace(' ', '-')}.txt")], show=False, timeout=60); f = OUT / f"sample-{name.replace(' ', '-')}.txt"; f.exists() and print("      " + "\n      ".join(f.read_text("utf-8", "replace").splitlines()[18:62]), flush=True)
    sh("log show --last 3m --style compact --predicate 'process == \"TextEdit\" AND (messageType == error OR messageType == fault)' 2>/dev/null | tail -25 | cut -c1-260", timeout=90)


def machine_works():
    (OUT / "probe-1.txt").write_text(""); (OUT / "probe-2.txt").write_text("")
    if usable("1"): check("test setup: Apple's own programs show their windows on this Mac", True); return
    why_not(); say("switching the icon service off instead"); a = f"gui/{os.getuid()}/com.apple.iconservices.iconservicesagent"; sh(["launchctl", "bootout", a], timeout=40); sh(["launchctl", "disable", a], timeout=40); sh("killall -9 TextEdit 'System Settings'; killall Dock Finder"); time.sleep(12)
    if not check("test setup: Apple's own programs show their windows on this Mac", usable("2")): why_not(); finish(); say("NOTHING ABOUT REKOUNTS CAN BE TESTED HERE"); sys.stdout.flush(); os._exit(0)


def install_new(): within(200, "1 open and drag", open_and_drag, "1-install", OLD)
def running(): return bool(pid_of("Rekounts")) and "Rekounts started" in log_from(0)


def start_new(): within(640, "3 first open", first_open, "3-new"); running() or clean_start()
def links(): within(60, "links to the settings", settings_links)
def allow_new(): within(230, "5 allow", allow_all, "5-new"); by_script_if_needed()
def reopen_new(): reopen("6-new"); menu_icon("6-new")
def dictate_new(): OLD_ONE.append(version()); within(150, "first dictation", dictate_or_follow_the_guide, "7-first-dictation"); w = dialogs(); check("a dictation raises no question of macOS", not w, [same(d) for d in w]); w and note("question-after-dictation", w[0])


def update_1_quit():
    global BEFORE
    menu_icon("u1", "Quit"); check("guide, updating 1: Quit in the menu of the menu-bar icon ends Rekounts", not pid_of("Rekounts")); quit_app(); (DATA / "config.json").exists() and set_config(sound_volume=0.05); BEFORE = entries() if (DATA / "history.db").exists() else []
def update_2_replace(): within(200, "update 2 replace", open_and_drag, "u2", NEW, True)


def update_3_minus():
    sh("killall 'System Settings'", show=False); time.sleep(1); ASKED.clear()
    for which in ("Accessibility", "Input Monitoring"):
        within(60, f"update 3 {which}", minus, which, "u3"); gone = row()[0] is None and remembered(which) == "nothing"
        if not check(f"guide, updating 3: Rekounts can be removed from {which} with the minus button", gone, remembered(which)): s = of_program("System Settings"); s and note(f"u3-{which}-still-there", s[0])
    say("password asked:", len(ASKED), "time(s)")


def update_4_open(): at = log_size(); within(460, "update 4 open", first_open, "u4"); "Rekounts started" in log_from(at) or clean_start()
def update_5_allow(): shot("u5-opened"); check("guide, updating 5: the Permissions window opens by itself", isinstance(state(), dict), state()); within(230, "update 5 allow", allow_all, "u5"); by_script_if_needed(); reopen("u5")


def update_6_dictate():
    within(150, "dictation after the update", dictate_or_follow_the_guide, "u6-after-the-update"); c = json.loads((DATA / "config.json").read_text()); now = entries()
    check("update 0.5.2 -> 0.5.3: settings kept", c.get("sound_volume") == 0.05, c.get("sound_volume")); check("update 0.5.2 -> 0.5.3: History kept", bool(BEFORE) and now[:len(BEFORE)] == BEFORE, f"{len(BEFORE)} before, {len(now)} now")


def install_published(): within(200, "1 open and drag", open_and_drag, "1-install", NEW)


# --- the quarantine-keeping check: does the marked app really start through Open Anyway? ----------------
def open_auth_rules(*rights):
    """Throwaway machine only: let the Gatekeeper-override question go through without a typed password, so the real Open Anyway path can be walked. Opens a named authorization rule, nothing about any account."""
    for r in rights:
        code, out = sh(["sudo", "security", "authorizationdb", "write", r, "allow"]); say(f"opened the rule {r}:", "ok" if code == 0 else out.strip())


def rights_evaluated():
    """Only the NAMES of the authorization rights the last override looked at (from authd); never a credential."""
    code, out = sh(["log", "show", "--last", "4m", "--style", "compact", "--predicate", 'process == "authd" AND composedMessage CONTAINS "evaluate right"'], show=False)
    return sorted(set(re.findall(r"evaluate right '([\w.-]+)'", out)))


def mark_on(): return sh(["xattr", "-p", "com.apple.quarantine", APP], show=False)[1].strip()


def running_path():
    """The full path the running Rekounts was started from: /Applications, or a Gatekeeper AppTranslocation copy."""
    pid = pid_of("Rekounts"); return sh(["ps", "-p", str(pid), "-o", "comm="], show=False)[1].strip() if pid else None


def finish_keep(tag, before, at, ok=None):
    if ok is None: ok = "Rekounts started" in log_from(at)
    after = mark_on(); path = running_path(); shot(f"{tag}-after-start")
    say("the mark 'from the internet' — before opening:", before or "(none)", "| after it started:", after or "(none)")
    say("Rekounts runs from:", path)
    check(f"{tag}: with the download mark still on, Rekounts starts by itself after Open Anyway", bool(ok) and bool(after), f"started={bool(ok)}, mark still there={bool(after)}")
    check(f"{tag}: it runs from /Applications, not a random AppTranslocation copy", bool(path) and "AppTranslocation" not in path and path.startswith("/Applications/"), path)
    return ok


def open_once(at, limit=220):
    """open -a once; wait for the start line, or for a blocking question of macOS. Returns ('started', None), ('blocked', dialog) or ('silent', None)."""
    subprocess.Popen(["open", "-a", APP], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); t = time.time()
    while time.time() - t < limit:
        if "Rekounts started" in log_from(at): return "started", None
        q = next((x for x in dialogs() if a_question(x) or wants_password(x)), None)
        if q is not None: return "blocked", q
        time.sleep(0.5)
    return "silent", None


def close_gatekeeper_windows():
    for d in dialogs():
        go = next((b for b in ("Cancel", "Done") if b in d[3]), None); go and press(d[3][go]); time.sleep(0.4)
    sh("killall 'System Settings' coreautha CoreServicesUIAgent universalAccessAuthWarn UserNotificationCenter", show=False); time.sleep(1.2)


def substitute(tag, before, at):
    """Stand-in for the human typing their password at Open Anyway, on a throwaway Mac. Two ways the coordinator named, in order; the download mark is kept on, no account is touched, security is not switched off globally."""
    say("=== STAND-IN for the human password (throwaway machine only); the download mark stays on ==="); close_gatekeeper_windows()
    # Way 1: a per-app Gatekeeper allowance, the way Open Anyway records one after you authenticate.
    code, out = sh(["sudo", "spctl", "--add", "--label", "RekountsStandIn", APP]); say("way 1 — `spctl --add` says:", f"exit {code}:", (out.strip() or "(no output)")[:200]); sh(["sudo", "spctl", "--enable", "--label", "RekountsStandIn"], show=False)
    at1 = log_size(); r, q = open_once(at1); say("way 1 — after spctl --add and open:", r + (f", macOS shows {same(q)}" if q else "")); q and note(f"{tag}-way1-blocked", q)
    if r == "started": check(f"{tag}: way 1 (spctl --add) lets the marked app start", True); return finish_keep(tag, before, at1, True)
    check(f"{tag}: way 1 (spctl --add) lets the marked app start", False, r if not q else "still blocked"); close_gatekeeper_windows()
    # Way 2: set the user-approved bit 0x0040 in the mark's first field, every other field unchanged — the state the mark is in once a person has approved the app.
    b2 = mark_on()
    if b2:
        parts = b2.split(";"); flags = int(parts[0], 16) | 0x0040; newmark = ";".join([f"{flags:04x}"] + parts[1:]); sh(["xattr", "-w", "com.apple.quarantine", newmark, APP]); say(f"way 2 — the user-approved bit 0x0040 on the mark: before {b2} -> after {mark_on()}")
    else: say("way 2 — no mark is left to set the bit on")
    at2 = log_size(); r, q = open_once(at2); say("way 2 — after the approved bit and open:", r + (f", macOS shows {same(q)}" if q else "")); q and note(f"{tag}-way2-blocked", q)
    if r != "started": check(f"{tag}: way 2 (user-approved bit) lets the marked app start", False, r if not q else "still blocked"); say("NEITHER way started it; this says nothing about the app itself"); close_gatekeeper_windows(); return None
    check(f"{tag}: way 2 (user-approved bit) lets the marked app start", True); return finish_keep(tag, before, at2, True)


def first_open_keep(tag):
    """The guide's open step, but the download mark is never taken off. The password is avoided by the opened rule, not by any account trick; if a password is still asked, a throwaway stand-in takes over and the mark stays on."""
    before = mark_on(); say("the mark 'from the internet' before opening:", before or "(none)")
    at = log_size(); subprocess.Popen(["open", "-a", APP], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); t = time.time(); started = lambda: "Rekounts started" in log_from(at)
    d = wait_for(260, lambda: next((x for x in dialogs() if a_question(x)), None) or (started() and "started")); say(f"after {time.time() - t:.0f} s")
    if d == "started": check(f"{tag}: a marked app should be blocked first, but it opened with no question", False, "no Open Anyway was needed"); return finish_keep(tag, before, at, True)
    if d is None: shot(f"{tag}-nothing"); check(f"{tag}: macOS shows a question for the marked app", False, windows()); return None
    note(f"{tag}-blocked", d); check(f"{tag}, guide 3: the marked app is blocked with Done and Move to Trash", {"Done", "Move to Trash"} <= set(d[3]), list(d[3])); go = next((x for x in ("Done", "OK") if x in d[3]), None); go and press(d[3][go]); say("pressed", go); time.sleep(1.5); b = None
    for page in ("com.apple.preference.security?Security", "com.apple.settings.PrivacySecurity.extension"):
        sh(["open", f"x-apple.systempreferences:{page}"], show=False); b = b or wait_for(20, lambda: next((e for e in everything("System Settings") if attr(e, "AXRole") == "AXButton" and "Open Anyway" in (attr(e, "AXTitle"), attr(e, "AXDescription"))), None))
        if b is not None: break
    time.sleep(1); shot(f"{tag}-open-anyway")
    if not check(f"{tag}, guide 3: Privacy & Security offers Open Anyway", b is not None): return None
    press(b); seen = set(); t2 = time.time(); steps = []
    while time.time() - t2 < 330 and log_size() <= at:
        q = sheet()
        for d in dialogs() + ([("System Settings", "a sheet in its window", *parts_of(q))] if q is not None else []):
            if same(d) in seen: continue
            time.sleep(0.8); seen.add(same(d)); note(f"{tag}-after-open-anyway-{len(seen)}", d); steps.append(list(d[3]) or d[0])
            if wants_password(d):
                note(f"{tag}-password", d); check(f"{tag}: Open Anyway needs no typed password once the rule is open", False, "rights it looked at: " + (", ".join(rights_evaluated()) or "(none — it is a LocalAuthentication admin check, not a right)")); go = d[3].get("Cancel"); go and press(go); say("left the password window by Cancel; the mark stays on; no password was looked for"); return substitute(tag, before, at)
            go = next((x for x in ("Open Anyway", "Open") if x in d[3]), None); go and press(d[3][go]); say("pressed", go)
        time.sleep(0.5)
    say("questions on the way:", steps); ok = wait_for(320, started); return finish_keep(tag, before, at, ok)


QSTARTED = [False]


def quar_rule(): open_auth_rules("com.apple.ServiceManagement.daemons.modify")
def quar_install(): within(200, "quar install", open_and_drag, "quar", NEW)
def quar_open(): QSTARTED[0] = bool(within(820, "quar first open", first_open_keep, "quar"))


def quar_permit():
    if not QSTARTED[0]: return say("the marked app did not start; the rest of the quar check is skipped")
    say("permissions set by script here; the visible clicks are proven in the guide walk"); quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, requirement()[1]); launch(); say("macOS remembers:", {n: remembered(n) for n in PANES})


def quar_dictate():
    if not QSTARTED[0]: return
    within(150, "quar dictation", dictate_or_follow_the_guide, "quar-dictation"); w = dialogs(); check("quar: a dictation into TextEdit raises no question of macOS", not w, [same(d) for d in w])


def quar_reopen():
    if not QSTARTED[0]: return
    quit_by_button(); launch(); qs = [d for d in dialogs() if a_question(d)]; check("quar: quitting and opening again asks nothing, no Open Anyway a second time", not qs, [same(d) for d in qs])


def quar_update():
    if not QSTARTED[0] or END - time.time() < 330: return say("the update part (Q5) is skipped: Q1-4 come first and there is little time left")
    quit_app(); sh(["tccutil", "reset", "All", BID]); within(200, "quar u install 0.5.2", open_and_drag, "quar-u052", OLD)
    if not within(820, "quar u open 0.5.2", first_open_keep, "quar-u052"): return say("Q5: the marked 0.5.2 did not start either; stopping the update part")
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, requirement()[1]); launch(); within(120, "quar u dictate 0.5.2", dictate_or_follow_the_guide, "quar-u052-dictation"); quit_app()
    within(200, "quar u replace 0.5.3", open_and_drag, "quar-u053", NEW, True); r = within(820, "quar u open 0.5.3", first_open_keep, "quar-u053")
    check("quar update: the replaced 0.5.3 starts through Open Anyway with the mark on", bool(r), r)


BEFORE = []
if __name__ == "__main__" and sys.argv[1] == "quar":
    # Does the PUBLISHED app really start through Open Anyway while the download mark is still on it, and from /Applications?
    run((about, machine, screen, machine_works, microphone, quar_rule, quar_install, quar_open, quar_permit, quar_dictate, quar_reopen, quar_update))
elif __name__ == "__main__" and sys.argv[1] == "newperson":
    run((about, machine, screen, machine_works, microphone, prepare, own_password, typing_probe, install_published, start_new, allow_new, reopen_new, dictate_new, update_1_quit))
elif __name__ == "__main__":
    # a new person installs the earlier preview (same windows, same steps), and later updates to the published one
    run((about, machine, screen, machine_works, microphone, prepare, own_password, install_new, start_new, links, allow_new, reopen_new, dictate_new,
         update_1_quit, update_2_replace, update_3_minus, update_4_open, update_5_allow, update_6_dictate, late, own, suite.quit_at_once, new_icon))
