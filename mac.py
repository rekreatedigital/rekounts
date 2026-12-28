"""Small helpers to use a Mac the way a person does. Throwaway test code for one release."""
import ctypes, hashlib, json, os, re, subprocess, sys, time, traceback
from pathlib import Path

import AppKit, ApplicationServices as AX, objc, Quartz

T0 = time.time()
OUT = Path("out").resolve(); OUT.mkdir(exist_ok=True)
BID = "com.rekreatedigital.rekounts"
APP = "/Applications/Rekounts.app"
DATA = Path.home() / "Library/Application Support/Rekounts"
LOG = DATA / "logs/rekounts.log"
SYS_DB = "/Library/Application Support/com.apple.TCC/TCC.db"
USER_DB = str(Path.home() / "Library/Application Support/com.apple.TCC/TCC.db")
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
    _n[0] += 1; p = OUT / f"{_n[0]:02d}-{name}.png"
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
    (OUT / f"ax-{tag}.txt").write_text("\n".join(lines), encoding="utf-8")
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
