"""Small helpers to use a Mac the way a person does. Throwaway test code for one release."""
import ctypes, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, time, traceback
from pathlib import Path

import AppKit, ApplicationServices as AX, objc, Quartz

T0 = time.time()
OUT = Path(os.environ.get("E2E_OUT", "out")).resolve(); OUT.mkdir(exist_ok=True)
BID = "com.rekreatedigital.rekounts"
APP = "/Applications/Rekounts.app"
DATA = Path.home() / "Library/Application Support/Rekounts"
LOG = DATA / "logs/rekounts.log"
SYS_DB = "/Library/Application Support/com.apple.TCC/TCC.db"
USER_DB = str(Path.home() / "Library/Application Support/com.apple.TCC/TCC.db")
CLIP = Path("jfk.flac").resolve()
results = []


def say(*a): print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


def check(what, ok, detail=""):
    results.append((bool(ok), what, str(detail)))
    say(("ok    " if ok else "FAIL  ") + what + (f"  [{detail}]" if detail != "" else ""))
    return bool(ok)


def step(fn, *a, **k):
    print(f"\n===== {fn.__name__} {a if a else ''}", flush=True)
    try: return fn(*a, **k)
    except Exception:
        say("STEP FAILED"); traceback.print_exc(file=sys.stdout); sys.stdout.flush()
        results.append((False, f"step {fn.__name__} raised", traceback.format_exc().strip().splitlines()[-1]))


def sh(cmd, timeout=60, show=True, limit=4000):
    try:
        r = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, errors="replace", timeout=timeout)
        out, code = (r.stdout + r.stderr).strip(), r.returncode
    except subprocess.TimeoutExpired as e:
        out, code = f"TIMEOUT after {timeout}s {(e.stdout or b'')[:300]}", 124
    if show:
        say("$", (cmd if isinstance(cmd, str) else " ".join(cmd))[:200], f"-> {code}")
        if out: print("      " + out[:limit].replace("\n", "\n      "), flush=True)
    return code, out


_n = [0]
def shot(name):
    _n[0] += 1; p = OUT / f"{_n[0]:02d}-{name.replace(' ', '-')}.png"
    code, out = sh(["screencapture", "-x", str(p)], timeout=20, show=False)
    say("screenshot", p.name, "" if code == 0 else f"failed: {out}")
    return p


# --- sound: CoreAudio's own switch for the default devices --------------------------------------
_ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
class _Addr(ctypes.Structure): _fields_ = [("sel", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("elem", ctypes.c_uint32)]
def _cc(s): return int.from_bytes(s.encode(), "big")


def audio_devices():
    addr, size = _Addr(_cc("dev#"), _cc("glob"), 0), ctypes.c_uint32()
    _ca.AudioObjectGetPropertyDataSize(1, ctypes.byref(addr), 0, None, ctypes.byref(size))
    ids = (ctypes.c_uint32 * (size.value // 4))()
    _ca.AudioObjectGetPropertyData(1, ctypes.byref(addr), 0, None, ctypes.byref(size), ids)
    found = {}
    for i in ids:
        a, s, ref = _Addr(_cc("lnam"), _cc("glob"), 0), ctypes.c_uint32(8), ctypes.c_void_p()
        if _ca.AudioObjectGetPropertyData(i, ctypes.byref(a), 0, None, ctypes.byref(s), ctypes.byref(ref)) == 0 and ref.value:
            found[str(objc.objc_object(c_void_p=ref.value))] = i
    return found


def use_device(dev):
    done = {}
    for kind in ("dIn ", "dOut", "sOut"):
        a, v = _Addr(_cc(kind), _cc("glob"), 0), ctypes.c_uint32(dev)
        done[kind] = _ca.AudioObjectSetPropertyData(1, ctypes.byref(a), 0, None, 4, ctypes.byref(v))
    return done


# --- keyboard: the same events a real keyboard produces -------------------------------------------
HID = Quartz.kCGEventSourceStateHIDSystemState
SRC = Quartz.CGEventSourceCreate(HID)
CTRL, CMD = 59, 55
F_CTRL, F_CMD = 0x40000 | 0x1, 0x100000 | 0x8


def key(code, down, flags=0):
    e = Quartz.CGEventCreateKeyboardEvent(SRC, code, down)
    Quartz.CGEventSetFlags(e, flags | 0x100)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)


def hotkey_down():
    key(CTRL, True, F_CTRL); time.sleep(0.06); key(CMD, True, F_CTRL | F_CMD)


def hotkey_up():
    key(CMD, False, F_CTRL); time.sleep(0.05); key(CTRL, False, 0)


def held(): return bool(Quartz.CGEventSourceKeyState(HID, CTRL)), bool(Quartz.CGEventSourceKeyState(HID, CMD))


# --- windows: read and press what is on screen ----------------------------------------------------
def attr(el, name):
    try: err, v = AX.AXUIElementCopyAttributeValue(el, name, None)
    except Exception: return None
    return v if err == 0 else None


def tree(el, parent=None, depth=0, budget=None, deep=26):
    budget = budget if budget is not None else [1500, time.time() + 20]
    if budget[0] <= 0 or time.time() > budget[1]: return
    budget[0] -= 1
    yield depth, el, parent
    if depth < deep:
        for c in attr(el, "AXChildren") or []:
            yield from tree(c, el, depth + 1, budget, deep)


def label(el):
    parts = []
    for a in ("AXTitle", "AXValue", "AXDescription"):
        v = attr(el, a)
        if v is not None and str(v) != "" and not str(v).startswith("<"): parts.append(f"{a[2:]}={str(v)[:160]!r}")
    return f"{attr(el, 'AXRole')}{'/' + str(attr(el, 'AXSubrole')) if attr(el, 'AXSubrole') else ''} " + " ".join(parts)


def pid_of(name):
    code, out = sh(["pgrep", "-x", name], show=False)
    return int(out.split()[0]) if code == 0 and out else None


def app_element(name):
    pid = pid_of(name)
    if not pid: return None
    el = AX.AXUIElementCreateApplication(pid); AX.AXUIElementSetMessagingTimeout(el, 3.0)
    return el


def dump(name, tag, show=False):
    """Write everything a process shows on screen to a file; return the texts."""
    el = app_element(name)
    if el is None: say(f"{name} is not running"); return []
    lines, texts = [], []
    for w in attr(el, "AXWindows") or []:
        for d, e, _ in tree(w):
            t = label(e); lines.append("  " * d + t)
            for a in ("AXValue", "AXTitle"):
                v = attr(e, a)
                if isinstance(v, str) and v.strip(): texts.append(v.strip())
    (OUT / f"ax-{tag.replace(' ', '-')}.txt").write_text("\n".join(lines), encoding="utf-8")
    if show: print("      " + "\n      ".join(lines[:60]), flush=True)
    return texts


def front():
    code, out = sh("lsappinfo info -only name $(lsappinfo front)", show=False)
    m = re.search(r'="(.*)"', out); return m.group(1) if m else out


def textedit_text():
    el = app_element("TextEdit")
    if el is None: return None
    for w in attr(el, "AXWindows") or []:
        for _, e, _ in tree(w):
            if attr(e, "AXRole") == "AXTextArea": return attr(e, "AXValue") or ""
    return None


# --- permissions ----------------------------------------------------------------------------------
def tcc(db, sql, show=False): return sh(["sudo", "sqlite3", db, sql], show=show)


def requirement(app=APP):
    """What macOS remembers about an app when somebody switches it on: its designated requirement."""
    _, out = sh(f"codesign -d -r- '{app}' 2>/dev/null", show=False)
    req = out.split("=>", 1)[1].strip()
    subprocess.run(["csreq", "-r-", "-b", "/tmp/e2e-req.bin"], input=req, text=True, check=True)
    return req, Path("/tmp/e2e-req.bin").read_bytes().hex()


def grant(client, services, hexreq=None, kind=0, restart=True):
    for s in services:
        db = USER_DB if s == "kTCCServiceMicrophone" else SYS_DB
        blob = f"X'{hexreq}'" if hexreq else "NULL"
        code, out = tcc(db, "INSERT OR REPLACE INTO access (service,client,client_type,auth_value,auth_reason,auth_version,csreq,indirect_object_identifier,flags,last_modified) "
                            f"VALUES ('{s}','{client}',{kind},2,4,1,{blob},'UNUSED',0,strftime('%s','now'))")
        if code: say("grant failed", s, client, out)
    if restart: restart_tccd()


THREE = ("kTCCServiceAccessibility", "kTCCServiceListenEvent", "kTCCServiceMicrophone")


def restart_tccd(): sh("sudo killall tccd", show=False); time.sleep(1.5)


def grants(why=""):
    for db in (SYS_DB, USER_DB):
        _, out = tcc(db, f"SELECT service, 'auth='||auth_value, 'reason='||auth_reason, 'csreq='||ifnull(hex(csreq),'none') FROM access WHERE client='{BID}'")
        for line in out.splitlines(): say(why, "system" if db == SYS_DB else "user  ", line)
    return True


# --- the app --------------------------------------------------------------------------------------
def install(dmg, name):
    """Drag-and-replace: the old bundle goes, the new one comes."""
    mount = f"/tmp/e2e-{name}"
    sh(["hdiutil", "attach", "-nobrowse", "-readonly", "-noverify", "-mountpoint", mount, str(dmg)], timeout=90, show=False)
    if Path(APP).exists(): sh(["rm", "-rf", "/Applications/Rekounts.app"], timeout=60)
    code, out = sh(["ditto", f"{mount}/Rekounts.app", APP], timeout=120)
    sh(["hdiutil", "detach", "-force", mount], show=False)
    _, v = sh(f"defaults read {APP}/Contents/Info CFBundleShortVersionString", show=False)
    req, _ = requirement()
    say(f"installed {name}: version {v}, macOS will know it as: {req}")
    return v, req


def log_from(offset): return LOG.read_bytes()[offset:].decode("utf-8", "replace") if LOG.exists() else ""
def log_size(): return LOG.stat().st_size if LOG.exists() else 0


def show_log(text, tag="log"):
    for line in text.splitlines():
        if " httpx " not in line: print(f"      {tag}: {line[:300]}", flush=True)


def launch(limit=240):
    """open -a, exactly like a double click, until the app says it is ready."""
    at, t = log_size(), time.time()
    sh(["open", "-a", APP], timeout=60)
    while time.time() - t < limit and "Rekounts started" not in log_from(at): time.sleep(0.5)
    took = time.time() - t; time.sleep(3)
    text = log_from(at); show_log(text)
    check("the app starts when opened normally", "Rekounts started" in text and pid_of("Rekounts"), f"{took:.0f} s")
    return text


def quit_app():
    pid = pid_of("Rekounts")
    if not pid: return
    a = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    asked = a.terminate() if a else False
    for _ in range(40):
        if not pid_of("Rekounts"): return say("the app quit when asked")
        time.sleep(0.25)
    say(f"the app did not quit when asked ({asked}); killing it"); sh(["kill", "-9", str(pid)]); time.sleep(1)


# --- clipboard -------------------------------------------------------------------------------------
def clipboard():
    pb = AppKit.NSPasteboard.generalPasteboard(); found = {}
    for t in pb.types() or []:
        d = pb.dataForType_(t)
        if d is not None: found[str(t)] = hashlib.sha256(bytes(d)).hexdigest()[:12] + f"/{len(d)}"
    return found


def words(text): return re.findall(r"[a-z']+", (text or "").lower())


# --- what both tests do ---------------------------------------------------------------------------
def machine():
    sh("sw_vers; uname -m; sysctl -n machdep.cpu.brand_string hw.ncpu hw.memsize; csrutil status; spctl --status; python -V")
    pid, chain = os.getpid(), []
    while pid > 1:
        _, o = sh(f"ps -o ppid=,comm= -p {pid}", show=False); pp, _, c = o.strip().partition(" "); chain.append(c.strip()); pid = int(pp)
    say("this test runs under:", " <- ".join(chain))
    # The test itself may need the right to press keys and to look at windows.
    ok = AX.AXIsProcessTrusted(), Quartz.CGPreflightPostEventAccess(), Quartz.CGPreflightListenEventAccess(), Quartz.CGPreflightScreenCaptureAccess()
    say("test may: read windows, press keys, see keys, see the screen =", ok)
    if not all(ok):
        for c in {sys.executable, os.path.realpath(sys.executable), *chain}:
            if c.startswith("/"): grant(c, ("kTCCServiceAccessibility", "kTCCServicePostEvent", "kTCCServiceListenEvent", "kTCCServiceScreenCapture"), kind=1, restart=False)
        restart_tccd()
        say("after granting:", AX.AXIsProcessTrusted(), Quartz.CGPreflightPostEventAccess(), Quartz.CGPreflightListenEventAccess(), Quartz.CGPreflightScreenCaptureAccess())
    tcc(SYS_DB, ".schema access", show=True)
    tcc(SYS_DB, "SELECT service,client,client_type,auth_value,auth_reason,csreq IS NULL FROM access ORDER BY 1,2", show=True)
    sh("sudo sqlite3 /var/db/auth.db \"SELECT name FROM rules WHERE name LIKE '%tcc%' OR name LIKE '%preferences%' OR name LIKE '%settings%' OR name LIKE '%privacy%'\"")
    global tcclog
    tcclog = open(OUT / "tccd.log", "wb")
    subprocess.Popen(["sudo", "log", "stream", "--style", "compact", "--info", "--debug", "--predicate", 'subsystem == "com.apple.TCC"'], stdout=tcclog, stderr=subprocess.STDOUT)


def microphone():
    sh("sudo killall coreaudiod"); time.sleep(4)
    found = audio_devices(); say("sound devices:", found)
    dev = next((i for n, i in found.items() if "BlackHole" in n), None)
    if dev is None:
        sh("url=$(curl -s https://formulae.brew.sh/api/cask/blackhole-2ch.json | python -c 'import json,sys; print(json.load(sys.stdin)[\"url\"])'); echo $url; curl -sSL -o /tmp/bh.pkg \"$url\" && sudo installer -pkg /tmp/bh.pkg -target / ; sudo killall coreaudiod", timeout=120)
        time.sleep(5); found = audio_devices(); say("sound devices:", found); dev = next(i for n, i in found.items() if "BlackHole" in n)
    say("BlackHole is now the microphone and the loudspeaker:", use_device(dev))
    # Control: without our app involved, does this microphone hear the clip at all?
    p = subprocess.Popen(["afplay", str(CLIP)])
    code, out = sh([sys.executable, "-c", "import sounddevice as sd, numpy as np; a=sd.rec(48000,samplerate=16000,channels=1,dtype='float32'); sd.wait(); print(sd.query_devices(kind='input')['name'], 'loudness', round(float((a**2).mean()**.5),4))"], timeout=20)
    p.kill()
    check("control: the virtual microphone hears the clip", code == 0 and float(out.split()[-1]) > 0.005, out[-120:])


def set_config(**changes):
    p = DATA / "config.json"; c = json.loads(p.read_text()); c.update(changes); p.write_text(json.dumps(c, indent=2)); say("config.json:", changes)


def fill_clipboard(text):
    """Text, formatted text and a picture at once, like copying from a web page."""
    pb = AppKit.NSPasteboard.generalPasteboard(); pb.clearContents()
    item = AppKit.NSPasteboardItem.alloc().init(); png = (OUT / "clip-picture.png")
    if not png.exists(): sh(["screencapture", "-x", "-R0,0,120,80", str(png)], show=False)
    item.setString_forType_(text, "public.utf8-plain-text")
    rtf = ("{\\rtf1\\ansi \\b " + text + "\\b0}").encode()
    item.setData_forType_(AppKit.NSData.dataWithBytes_length_(rtf, len(rtf)), "public.rtf")
    if png.exists():
        b = png.read_bytes(); item.setData_forType_(AppKit.NSData.dataWithBytes_length_(b, len(b)), "public.png")
    pb.writeObjects_([item])


def tap(): hotkey_down(); time.sleep(0.08); hotkey_up()


def dictate(name, wait=150, secs=0, expect=("ask", "country", "fellow", "americans"), nothing=False, times=1, hands_free=False):
    """Speak into the virtual microphone and see what arrives in TextEdit."""
    doc = OUT / f"{name}.txt"; doc.write_text("")
    sh(["open", "-a", "TextEdit", str(doc)]); time.sleep(3)
    say("in front:", front(), "| the document says:", repr(textedit_text()))
    fill_clipboard(f"my own clipboard, before {name}"); before = clipboard()
    at = log_size()
    if hands_free: tap(); time.sleep(0.05); tap()
    else: hotkey_down()
    t = time.time(); time.sleep(1.0); say("keys held (control, command):", held())
    for i in range(times):
        p = subprocess.Popen(["afplay", *(["-t", str(secs)] if secs else []), str(CLIP)])
        if i == 0: time.sleep(min(5, (secs or 11) - 2)); shot(f"{name}-speaking")
        say("still held:", held()); p.wait()
    time.sleep(0.4); say(f"{'tapping to stop' if hands_free else 'releasing'} after {time.time() - t:.1f} s; held until now:", held())
    tap() if hands_free else hotkey_up()
    t = time.time(); text = ""; time.sleep(0.15); say("just after letting go:", held())
    while time.time() - t < wait:
        text = textedit_text() or ""
        if text.strip(): break
        if any(s in log_from(at) for s in ("No speech", "Transcription failed", "Microphone error", "dictation timing")) and time.time() - t > 3: time.sleep(1.5); text = textedit_text() or ""; break
        time.sleep(0.2)
    took = time.time() - t; time.sleep(1.5); shot(f"{name}-after")
    show_log(log_from(at)); say("TextEdit now says:", repr(text)); (OUT / f"{name}-arrived.txt").write_text(text or "")
    w = words(text); after = clipboard()
    if nothing: return check(f"{name}: nothing arrives, as expected without permissions", not text, repr(text))
    check(f"{name}: the spoken words arrive in TextEdit", all(x in w for x in expect) and w.count("fellow") == times, f"{took:.1f} s after release: {text!r}")
    check(f"{name}: the clipboard is what it was before", before == after and before, f"{len(before)} kinds of content, same bytes: {before == after}")
    say("keys some seconds after the paste:", held(), "flags:", hex(Quartz.CGEventSourceFlagsState(HID)), hex(Quartz.CGEventSourceFlagsState(0)), "pbpaste:", sh(["pbpaste"], show=False)[1][:80])
    return text


def history():
    db = DATA / "history.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            n = c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]; say("history table", t, n)
        return True


def finish():
    print("\n===== leftovers")
    sh("ls -la ~/Library/Logs/DiagnosticReports/ /Library/Logs/DiagnosticReports/ | grep -i rekounts")
    for p in list((Path.home() / "Library/Logs/DiagnosticReports").glob("Rekounts*"))[:3]: shutil.copy(p, OUT / p.name)
    for n in ("logs/rekounts.log", "logs/rekounts-crash.log", "config.json"):
        if (DATA / n).exists(): shutil.copy(DATA / n, OUT / Path(n).name)
    sh("sudo pkill -f 'log stream'; pkill -f observer.py", show=False)
    print("\n===== SUMMARY")
    for ok, what, detail in results: print(("ok    " if ok else "FAIL  ") + what + (f"  [{detail[:400]}]" if detail else ""))
