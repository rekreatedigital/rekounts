"""A whole dictation the way a person does it: microphone, hotkey, speech, text in another program.

Throwaway check for one release. It presses keys, moves the mouse and changes the clipboard, so it only
runs on GitHub's throwaway computers.        usage: e2e.py <folder with the downloads> <part>
"""
import ctypes, difflib, hashlib, http.server, json, os, random, re, secrets, shutil, sqlite3, subprocess, sys, threading, time, traceback, wave
from ctypes import wintypes as w
from pathlib import Path


def second_program(path):
    """`e2e.py --window <file>`: a small program with a text field. It writes what is in the field to a file.
    <file>.late: for how many seconds it is busy after Ctrl+V, before it reads the clipboard."""
    import tkinter as tk
    root = tk.Tk(); root.title("Second program"); root.geometry("860x500+60+60")
    field = tk.Text(root, font=("Segoe UI", 16), wrap="word"); field.pack(fill="both", expand=True); field.focus_set(); last = [None]
    def look():
        now = field.get("1.0", "end-1c")
        if now != last[0]:
            try: Path(path + ".new").write_text(now, encoding="utf-8"); os.replace(path + ".new", path); last[0] = now
            except OSError: pass                      # being read right now: next time
        root.after(30, look)
    def busy(event):
        try: time.sleep(float(Path(path + ".late").read_text()))
        except (OSError, ValueError): pass
    menu = tk.Menu(root, tearoff=0); menu.add_command(label="Paste", underline=0, command=lambda: field.event_generate("<<Paste>>"))
    field.bind("<<Paste>>", busy); field.bind("<ButtonRelease-3>", lambda event: menu.tk_popup(event.x_root, event.y_root)); look(); root.mainloop()


if sys.argv[1:2] == ["--window"]: second_program(sys.argv[2]); sys.exit()
if os.environ.get("GITHUB_ACTIONS") != "true": sys.exit("Only for throwaway computers: this presses keys and changes the clipboard.")

import mics, winsound
from PIL import ImageGrab

FILES = Path(sys.argv[1]).resolve(); OUT = Path("out").resolve(); OUT.mkdir(exist_ok=True)
SHARED = Path(os.environ["PUBLIC"]) / "e2e"; SHARED.mkdir(exist_ok=True)
DATA = LOG = Path("not known yet")
PART = sys.argv[2]; T0 = time.time(); checks, stories = [], []


def say(text): print(f"[{time.time() - T0:6.1f}] {text}", flush=True)


def check(what, ok, detail=""):
    checks.append((bool(ok), what, str(detail))); say(("ok    " if ok else "FAIL  ") + what + (f"  [{detail}]" if detail != "" else ""))
    return bool(ok)


def shot(name):
    try: ImageGrab.grab(include_layered_windows=True).save(OUT / (re.sub(r"[^\w-]+", "-", name) + ".png"))
    except Exception as e: say(f"no screenshot of {name}: {e}")


def ps(command, timeout=90):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false;" + command],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return (r.stdout + r.stderr).strip("\ufeff \r\n")


# --- Windows -------------------------------------------------------------------------------------------------
u, k, adv = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "kernel32", "advapi32"))
EACH = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
for lib, name, result, *args in (
        (u, "GetForegroundWindow", w.HWND), (u, "SetForegroundWindow", w.BOOL, w.HWND), (u, "GetClassNameW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int),
        (u, "GetWindowTextW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int), (u, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD)),
        (u, "EnumWindows", w.BOOL, EACH, w.LPARAM), (u, "EnumChildWindows", w.BOOL, w.HWND, EACH, w.LPARAM), (u, "IsWindowVisible", w.BOOL, w.HWND),
        (u, "ShowWindow", w.BOOL, w.HWND, ctypes.c_int), (u, "SetWindowPos", w.BOOL, w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT), (u, "GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT)),
        (u, "SendMessageTimeoutW", ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPVOID, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t)), (u, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int),
        (u, "GetClipboardSequenceNumber", w.DWORD), (u, "OpenClipboard", w.BOOL, w.HWND), (u, "CloseClipboard", w.BOOL), (u, "EnumClipboardFormats", w.UINT, w.UINT),
        (u, "GetClipboardData", w.HANDLE, w.UINT), (u, "GetClipboardFormatNameW", ctypes.c_int, w.UINT, w.LPWSTR, ctypes.c_int),
        (k, "GlobalSize", ctypes.c_size_t, w.HANDLE), (k, "GlobalLock", w.LPVOID, w.HANDLE), (k, "GlobalUnlock", w.BOOL, w.HANDLE),
        (k, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD), (k, "CloseHandle", w.BOOL, w.HANDLE), (k, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD),
        (k, "GetExitCodeProcess", w.BOOL, w.HANDLE, ctypes.POINTER(w.DWORD)), (k, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))):
    f = getattr(lib, name); f.restype, f.argtypes = result, args


class KI(ctypes.Structure): _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]
class MI(ctypes.Structure): _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]
class IU(ctypes.Union): _fields_ = [("ki", KI), ("mi", MI)]
class INPUT(ctypes.Structure): _fields_ = [("type", w.DWORD), ("u", IU)]
u.SendInput.argtypes = [w.UINT, ctypes.POINTER(INPUT), ctypes.c_int]

# Scan codes, as a keyboard sends them. Above 0xFF: an "extended" key.
SCAN = {"ctrl": 0x1D, "win": 0x15B, "v": 0x2F, "a": 0x1E, "end": 0x14F, "del": 0x153, "esc": 0x01, "d": 0x20, "c": 0x2E, "p": 0x19}


def key(name, down=True):
    s, i = SCAN[name], INPUT(type=1); i.u.ki = KI(0, s & 0xFF, 8 | (s > 0xFF) | (0 if down else 2), 0, 0)
    if u.SendInput(1, ctypes.byref(i), ctypes.sizeof(i)) != 1: raise OSError(f"Windows refused the key {name}")


def chord(*names):
    for n in names: key(n); time.sleep(.03)
    for n in reversed(names): key(n, False); time.sleep(.03)


def click(x, y):
    u.SetCursorPos(int(x), int(y)); time.sleep(.08)
    for flag in (2, 4):
        i = INPUT(type=0); i.u.mi = MI(0, 0, 0, flag, 0, 0); u.SendInput(1, ctypes.byref(i), ctypes.sizeof(i)); time.sleep(.05)


def label(h, call=u.GetWindowTextW):
    b = ctypes.create_unicode_buffer(300); call(h, b, 300); return b.value


def exe_of(h):
    pid = w.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid)); p = k.OpenProcess(0x1000, False, pid.value)
    if not p: return "?"
    b, n = ctypes.create_unicode_buffer(600), w.DWORD(600); k.QueryFullProcessImageNameW(p, 0, b, ctypes.byref(n)); k.CloseHandle(p); return b.value


def windows(parent=None):
    found = []; each = EACH(lambda h, _: found.append(h) or True)
    u.EnumChildWindows(parent, each, 0) if parent else u.EnumWindows(each, 0)
    return found if parent else [h for h in found if u.IsWindowVisible(h)]


def wait(what, get, limit=30):
    end = time.time() + limit
    while time.time() < end:
        got = get()
        if got: return got
        time.sleep(.05)
    raise TimeoutError(f"{what}: nothing after {limit} s")


def in_front():
    h = u.GetForegroundWindow(); return h and (h, label(h, u.GetClassNameW), label(h)[:60], Path(exe_of(h)).name)


class STARTUP(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("r", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), *[(n, w.DWORD) for n in ("x", "y", "xs", "ys", "xc", "yc", "fill", "flags")], ("show", w.WORD), ("cb2", w.WORD), ("r2", w.LPVOID), ("i", w.HANDLE), ("o", w.HANDLE), ("e", w.HANDLE)]
class STARTED(ctypes.Structure): _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]
adv.CreateProcessWithLogonW.argtypes = [w.LPCWSTR] * 3 + [w.DWORD, w.LPCWSTR, w.LPWSTR, w.DWORD, w.LPVOID, w.LPCWSTR, ctypes.POINTER(STARTUP), ctypes.POINTER(STARTED)]
adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]; adv.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]


class Person:
    """Somebody with a normal Windows account. On GitHub's computers every program runs as administrator; at home
    neither Rekounts nor Notepad does. So Rekounts and the other programs are installed and started by this user."""
    name = "tester"

    def __init__(self):
        self.password = "Aa1!" + secrets.token_hex(5); subprocess.run(["net", "user", self.name, self.password, "/add"], check=True, capture_output=True)
        self.run("ping.exe -n 1500 127.0.0.1", hidden=True)                                      # makes Windows create the user's folders, and keeps their settings open
        self.sid = ps(f"(Get-LocalUser {self.name}).SID.Value"); self.home = Path(ps(f"(Get-CimInstance Win32_UserProfile|?{{$_.SID -eq '{self.sid}'}}).LocalPath"))
        say(f"an ordinary user: {self.home}, member of: " + ps(f"(Get-LocalGroup|?{{(Get-LocalGroupMember $_ -ErrorAction SilentlyContinue).SID.Value -contains '{self.sid}'}}).Name -join ', '"))

    def run(self, command, hidden=False, limit=None):
        s, p = STARTUP(), STARTED(); s.cb = ctypes.sizeof(s)
        if hidden: s.flags, s.show = 1, 0
        if not adv.CreateProcessWithLogonW(self.name, ".", self.password, 1, None, ctypes.create_unicode_buffer(command), 0, None, str(SHARED), ctypes.byref(s), ctypes.byref(p)): raise ctypes.WinError(ctypes.get_last_error())
        if limit is None: return p.pid
        if k.WaitForSingleObject(p.process, limit * 1000): raise TimeoutError(command[:60])
        c = w.DWORD(); k.GetExitCodeProcess(p.process, ctypes.byref(c)); return c.value


def owner(pid): return ps(f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'|Invoke-CimMethod -MethodName GetOwner).User")


def administrator(pid):
    """Does this program have administrator rights? True, False, or None when Windows does not tell us."""
    p, t, e, n = k.OpenProcess(0x1000, False, pid), w.HANDLE(), w.DWORD(), w.DWORD()
    if not p or not adv.OpenProcessToken(p, 8, ctypes.byref(t)): return None
    return bool(e.value) if adv.GetTokenInformation(t, 20, ctypes.byref(e), 4, ctypes.byref(n)) else None


person = None
def home(): return person.home if person else Path(os.environ["USERPROFILE"])


def begin(command, limit=None):
    """Start a program as the ordinary user, or as ourselves (administrator) when there is none."""
    if person: return person.run(command, hidden=command.startswith("reg.exe"), limit=limit)
    return subprocess.run(command, timeout=limit).returncode if limit else subprocess.Popen(command).pid


# --- the clipboard, looked at from outside --------------------------------------------------------------------
KINDS = {1: "TEXT", 7: "OEMTEXT", 8: "DIB", 13: "UNICODETEXT", 15: "FILES", 16: "LOCALE", 17: "DIBV5"}


def clipboard():
    """Everything on it: kind -> size and fingerprint. Rounding of memory blocks (zeros at the end) does not count."""
    wait("clipboard", lambda: u.OpenClipboard(None), 5); found, kind = {}, 0
    try:
        while kind := u.EnumClipboardFormats(kind):
            name = KINDS.get(kind) or label(kind, u.GetClipboardFormatNameW) or str(kind)
            if kind in (2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E) or name == "ExcludeClipboardContentFromMonitorProcessing": continue
            h = u.GetClipboardData(kind); p = h and k.GlobalLock(h)
            if p: data = ctypes.string_at(p, k.GlobalSize(h)).rstrip(b"\0"); k.GlobalUnlock(h); found[name] = f"{len(data)}:{hashlib.sha1(data).hexdigest()[:8]}"
    finally: u.CloseClipboard()
    return found


def copied(): return ps("Get-Clipboard -Raw")


def copy(what):
    """Put something there the way another program does."""
    if what == "<picture>":
        ps("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;$b=New-Object Drawing.Bitmap 320,200;$g=[Drawing.Graphics]::FromImage($b);$g.Clear('Orange');$g.FillEllipse([Drawing.Brushes]::Navy,40,30,200,120);[Windows.Forms.Clipboard]::SetImage($b)")
    elif what == "<files>": ps(f"Set-Clipboard -Path '{FILES / 'jfk.flac'}','{FILES / 'physicsworks.wav'}'")
    else: ps("Set-Clipboard -Value '" + what.replace("'", "''") + "'")


# --- the other programs ----------------------------------------------------------------------------------------
class Target:
    def text(self): raise NotImplementedError

    def middle(self):
        r = w.RECT(); u.GetWindowRect(self.hwnd, ctypes.byref(r)); return (r.left + r.right) / 2, (r.top + r.bottom) / 2 + 20

    def focus(self, end=True):
        """Bring it to the front and click into it."""
        u.ShowWindow(self.hwnd, 9)
        for order in (-1, -2): u.SetWindowPos(self.hwnd, order, 60, 60, 860, 500, 0x0050)     # on top, but not for good
        u.SetForegroundWindow(self.hwnd); time.sleep(.2); click(*self.middle()); time.sleep(.2)
        if end: chord("ctrl", "end"); time.sleep(.1)
        return u.GetForegroundWindow() == self.hwnd

    def clear(self):
        self.focus(); chord("ctrl", "a"); chord("del"); wait(f"an empty {self.name}", lambda: not self.text(), 3)


class Notepad(Target):
    name = "Notepad"

    def open(self):
        old = windows(); begin("notepad.exe")
        self.hwnd = wait("Notepad", lambda: next((h for h in windows() if h not in old and label(h, u.GetClassNameW) == "Notepad"), None)); time.sleep(1.5)
        self.field = wait("Notepad's text field", lambda: next((h for h in windows(self.hwnd) if label(h, u.GetClassNameW) in ("Edit", "RichEditD2DPT")), None))
        exe = exe_of(self.hwnd); say(f"Notepad: {exe}, version " + ps(f"(Get-Item '{exe}').VersionInfo.FileVersion") + f", field {label(self.field, u.GetClassNameW)}"); return self

    def text(self):
        n = ctypes.c_size_t(); u.SendMessageTimeoutW(self.field, 0x0E, 0, None, 2, 1000, ctypes.byref(n)); b = ctypes.create_unicode_buffer(n.value + 2)
        u.SendMessageTimeoutW(self.field, 0x0D, n.value + 1, ctypes.cast(b, w.LPVOID), 2, 1000, ctypes.byref(n)); return b.value.replace("\r\n", "\n").replace("\r", "\n")


class Window(Target):
    name = "a small Python program"

    def open(self):
        self.file = SHARED / "window.txt"; shutil.copy(__file__, SHARED / "window.py"); begin(f'"{Path(sys.executable).with_name("pythonw.exe")}" "{SHARED / "window.py"}" --window "{self.file}"')
        self.hwnd = wait("the window", lambda: next((h for h in windows() if label(h) == "Second program"), None)); wait("its file", self.file.exists); return self

    def text(self):
        try: self.last = self.file.read_text(encoding="utf-8")
        except OSError: pass
        return self.last


PAGE = """<!doctype html><meta charset=utf-8><title>Text field on a web page</title><body style="font:18px sans-serif"><p>A web page with a text field</p>
<textarea id=t autofocus style="width:96%;height:320px;font:20px sans-serif"></textarea><script>let last=null;setInterval(()=>{if(t.value!==last){last=t.value;fetch('/',{method:'POST',body:last})}},30)</script>"""


class Edge(Target):
    name = "a web page in Edge"; last = None; program = "Microsoft/Edge/Application/msedge.exe"; kind = "Chrome_WidgetWin"
    options = '--no-first-run --no-default-browser-check --disable-sync "--user-data-dir={folder}" --app={page}'

    def open(self):
        me = self

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self): self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(PAGE.encode())
            def do_POST(self): me.last = self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8"); self.send_response(204); self.end_headers()
            def log_message(self, *a): pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page); threading.Thread(target=server.serve_forever, daemon=True).start()
        exe = next(p for p in (Path(os.environ[v]) / self.program for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists()); folder = SHARED / type(self).__name__
        if self.kind == "MozillaWindowClass":
            folder.mkdir(); (folder / "user.js").write_text("".join(f'user_pref("{n}", {v});\n' for n, v in {"browser.aboutwelcome.enabled": "false", "browser.preonboarding.enabled": "false", "termsofuse.bypassNotification": "true",
                "datareporting.policy.dataSubmissionEnabled": "false", "browser.shell.checkDefaultBrowser": "false", "browser.startup.homepage_override.mstone": '"ignore"'}.items()))
        begin(f'"{exe}" ' + self.options.format(folder=folder, page=f"http://127.0.0.1:{server.server_port}/"))
        self.hwnd = wait(self.name, lambda: next((h for h in windows() if "Text field on a web page" in label(h) and label(h, u.GetClassNameW).startswith(self.kind)), None), 60)
        wait("the page", lambda: self.last is not None, 30); time.sleep(2); return self

    def text(self): return self.last or ""


class Chrome(Edge):
    name = "a web page in Chrome"; program = "Google/Chrome/Application/chrome.exe"; options = Edge.options.replace("--app=", "")


class Firefox(Edge):
    name = "a web page in Firefox"; program = "Mozilla Firefox/firefox.exe"; kind = "MozillaWindowClass"; options = '-no-remote -profile "{folder}" {page}'


class Watch(threading.Thread):
    """Looks 30 times a second at what is in front and what the text field holds, and remembers every change."""
    target = None

    def __init__(self): super().__init__(daemon=True); self.seen = []

    def run(self):
        last = {}
        while True:
            try:
                t = self.target; now = {"front": in_front(), "clipboard": u.GetClipboardSequenceNumber()}
                if t: now["text"] = (t.name, t.text())
                for what, value in now.items():
                    if value and last.get(what) != value: self.seen.append((time.time(), what, value)); last[what] = value
            except Exception as e: say(f"(watching: {type(e).__name__}: {e})"); time.sleep(.5)
            time.sleep(.03)

    def since(self, start, what): return [(t, v) for t, kind, v in list(self.seen) if t >= start and kind == what]


watch = Watch(); watch.start()


# --- the app ----------------------------------------------------------------------------------------------------
class App:
    def click_entry(self):
        entry = next(x for x in (home() / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs").rglob("Rekounts*.lnk") if "ninstall" not in x.name); begin(f'rundll32.exe shell32.dll,ShellExec_RunDLL "{entry}"')

    def start(self, name, limit=300):
        """From its entry in the Start menu, like a person."""
        before = LOG.stat().st_size if LOG.exists() else 0; t = time.time(); self.click_entry()
        def pid(): return re.findall(r'"Rekounts\.exe","(\d+)"', subprocess.run(["tasklist", "/fi", "imagename eq Rekounts.exe", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace").stdout)
        self.pid = int(wait("the app's process", pid, 30)[0]); self.handle = k.OpenProcess(0x101000, False, self.pid)
        while time.time() - t < limit and self.running() and "Rekounts started" not in self.log(before): time.sleep(.3)
        check(f"{name}: the app starts", self.running() and "Rekounts started" in self.log(before), f"{time.time() - t:.0f} s with the download of the speech model"); time.sleep(4); shot(f"{name} started")
        for line in self.log(before).splitlines():
            if not re.search(r"download \d+%", line): say("   log: " + line[:220])
        say(f"   Rekounts is program {self.pid}, started by {owner(self.pid)}"); return self.log(before)

    def running(self): return k.WaitForSingleObject(self.handle, 0) == 258

    def end(self): c = w.DWORD(); k.GetExitCodeProcess(self.handle, ctypes.byref(c)); return hex(c.value)

    def stop(self): subprocess.run(["taskkill", "/f", "/pid", str(self.pid)], capture_output=True); time.sleep(2)

    def log(self, start): return LOG.read_bytes()[start:].decode("utf-8", "replace") if LOG.exists() else ""


def history():
    db = DATA / "history.db"
    if not db.exists(): return []
    c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try: return c.execute("select cleaned_text, inserted, round(duration_s, 1) from entries order by id").fetchall()
    finally: c.close()


# --- speech ------------------------------------------------------------------------------------------------------
JFK = "And so my fellow Americans ask not what your country can do for you ask what you can do for your country"
PHYSICS = "Now I want to return to the conservation of mechanical energy. I have here a pendulum."
LECTURE = "conservation of mechanical energy pendulum"
NUMBER = "0917 123 4567"
SECOND = "This is the second message. It has to arrive after the first one."
TAP = .08


def prepare():
    import numpy as np, soundfile as sf
    a, r = sf.read(FILES / "jfk.flac", dtype="float32", always_2d=True); sf.write(FILES / "jfk.wav", a.mean(axis=1), r, subtype="PCM_16")
    a, r = sf.read(FILES / "physicsworks.wav", dtype="float32", always_2d=True); sf.write(FILES / "physics.wav", np.concatenate([np.zeros(int(.3 * r), "float32"), a[:int(9.4 * r)].mean(axis=1)]), r, subtype="PCM_16")
    sf.write(FILES / "lecture.wav", a.mean(axis=1), r, subtype="PCM_16")
    lines = {"number": "zero nine one seven one two three four five six seven", "second": SECOND}
    say("Windows' own voices: " + ps("Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;($s.GetInstalledVoices()|%{$_.VoiceInfo.Name}) -join ', ';" +
        "".join(f"$s.SetOutputToWaveFile('{FILES / n}.wav');$s.Speak('{t}');" for n, t in lines.items()) + "$s.Dispose()"))


def length(clip): f = wave.open(str(FILES / f"{clip}.wav")); return f.getnframes() / f.getframerate()


def play(clip): winsound.PlaySound(str(FILES / f"{clip}.wav"), winsound.SND_FILENAME | winsound.SND_ASYNC)


def microphone():
    """The part that is only our set-up: does the microphone hear what the loudspeaker plays?"""
    import numpy as np, sounddevice as sd
    say("sound devices:\n" + str(sd.query_devices()))
    play("jfk"); a = sd.rec(int(5 * 16000), samplerate=16000, channels=1, dtype="float32", blocking=True); winsound.PlaySound(None, 0)
    return check("set-up: the microphone hears the loudspeaker", float(np.sqrt((a ** 2).mean())) > .005, f"{sd.query_devices(kind='input')['name']}, level {float(np.sqrt((a ** 2).mean())):.3f}, peak {float(abs(a).max()):.2f}")


def up(*names):
    for n in names: key(n, False); time.sleep(.04)


def hold(clip, downs=("ctrl", "win"), ups=("win", "ctrl"), picture=None, silence=0.8):
    """Keep the hotkey down while someone talks. A held key repeats, as on a real keyboard."""
    done = threading.Event(); t = {}
    def repeat():
        if not done.wait(.5):
            while not done.wait(.033): key(downs[-1])
    try:
        t["pressed"] = time.time()
        for n in downs: key(n); time.sleep(.05)
        r = threading.Thread(target=repeat); r.start()
        if clip:
            time.sleep(.6); play(clip); time.sleep(length(clip) * .6)
            if picture: shot(picture)
            time.sleep(max(0, t["pressed"] + .7 + length(clip) + .6 - time.time()))
        else: time.sleep(silence)
        done.set(); r.join(); up(*ups); t["released"] = time.time()
    finally:
        done.set(); time.sleep(.05)
        for n, code in (("win", 0x5B), ("ctrl", 0x11)):
            if u.GetAsyncKeyState(code) & 0x8000: key(n, False)
    return t


def tap(): key("ctrl"); key("win"); time.sleep(TAP); up("win", "ctrl")


def talk_hands_free(clip, picture=None):
    """Tap twice, talk with the hands off the keyboard, tap once."""
    t = {"pressed": time.time()}; tap(); time.sleep(.08); tap(); time.sleep(.6); play(clip); time.sleep(length(clip) * .6)
    if picture: shot(picture)
    time.sleep(length(clip) * .4 + .7); tap(); t["released"] = time.time(); return t


# --- what is checked ---------------------------------------------------------------------------------------------
def words(s): return re.findall(r"[a-z0-9]+", s.lower().replace("'", ""))


def like(got, want):
    if not re.search("[A-Za-z]", want): got, want = " ".join(re.findall(r"\d", got)), " ".join(re.findall(r"\d", want))
    return difflib.SequenceMatcher(None, words(got), words(want), autojunk=False).ratio()


def texts(start): return [(t, v[1]) for t, v in watch.since(start, "text") if v[1]]


def wait_text(start, count=1, limit=45, quiet=1.5):
    """Until the field has changed `count` times and stays as it is."""
    end = time.time() + limit
    while time.time() < end:
        got = texts(start)
        if len(got) >= count and time.time() - got[-1][0] > quiet: break
        time.sleep(.05)
    return texts(start)


def dictation(name, app, target, clip, want, before="", talk=hold, enough=.9, patience=45, **how):
    say(f"----- {name}: into {target.name}, on the clipboard: {before!r}"); watch.target = target; target.clear(); copy(before); had = clipboard()
    rows, start_log = len(history()), LOG.stat().st_size; check(f"{name}: {target.name} is in front", target.focus()); shot(f"{name} 1 before"); start = time.time()
    t = talk(clip, picture=f"{name} 2 talking", **how); got = wait_text(t["pressed"], limit=patience); shot(f"{name} 3 text")
    text = target.text(); front = {v[1:] for _, v in watch.since(start, "front") if v[0] != target.hwnd}
    check(f"{name}: the words arrive in {target.name}", got and like(text, want) >= enough, f"{like(text, want):.0%} the same, {got[0][0] - t['released']:.1f} s after letting go: {text!r}" if got else f"nothing arrived: {text!r}")
    check(f"{name}: nothing else came to the front", not front, front or "")
    time.sleep(.6); now = clipboard(); check(f"{name}: the clipboard is as before", now == had, f"{had} -> {now}" if now != had else ", ".join(had))
    if not before.startswith("<"):
        chord("ctrl", "v"); time.sleep(.6); check(f"{name}: Ctrl+V pastes what was copied before", target.text() == text + before and copied() == before, repr(target.text()[len(text):]))
    check(f"{name}: the app is still running", app.running(), "" if app.running() else f"ended with {app.end()}")
    new = history()[rows:]; check(f"{name}: it is in History", [r[:2] for r in new] == [(text, 1)], new)
    lines = app.log(start_log).splitlines(); check(f"{name}: no errors in the app's log", not [x for x in lines if " ERROR " in x or "Traceback" in x])
    for x in lines: say("   log: " + x[:330])
    stories.append((name, target.name, text)); return text


def two_in_a_row(name, app, target, first, want1, second, want2, before="7", talk=hold, gap=.25):
    say(f"----- {name}: a second dictation while the first text is still being written"); watch.target = target; target.clear(); copy(before); had = clipboard()
    rows, start_log = len(history()), LOG.stat().st_size; target.focus(); a = hold(first); time.sleep(gap); b = talk(second, picture=f"{name} 2 second one"); got = wait_text(a["pressed"], 2); shot(f"{name} 3 both")
    text, new = target.text(), history()[rows:]
    say(f"   first: let go at 0.0 s; second: pressed at {b['pressed'] - a['released']:.1f} s, let go at {b['released'] - a['released']:.1f} s; the field changed at " + ", ".join(f"{t - a['released']:.1f} s" for t, _ in got))
    early = got and b["pressed"] < got[0][0]
    if gap < 1: check(f"{name}: the second one began before the first text was there", early)
    else: say(f"   the second one began {'before' if early else 'after'} the first text was there")
    check(f"{name}: both are in History, in order", len(new) == 2 and like(new[0][0], want1) >= .9 and like(new[1][0], want2) >= .8 and [r[1] for r in new] == [1, 1], new)
    check(f"{name}: both arrive in {target.name}, in order", len(new) == 2 and text.replace(" ", "") == (new[0][0] + new[1][0]).replace(" ", ""), repr(text))
    time.sleep(.6); now = clipboard(); check(f"{name}: the clipboard is as before", now == had, f"{had} -> {now}" if now != had else copied()); check(f"{name}: the app is still running", app.running())
    for x in app.log(start_log).splitlines(): say("   log: " + x[:330])
    stories.append((name, target.name, text))


def start_menu(app, target):
    """Not a word, in every order the two keys can go down and up. Does Windows open its Start menu?"""
    watch.target = target; target.clear(); rows = len(history())
    for downs in (("ctrl", "win"), ("win", "ctrl")):
        for ups in (("ctrl", "win"), ("win", "ctrl")):
            target.focus(); start = time.time(); hold(None, downs, ups); time.sleep(1.5); front = [v[1:] for _, v in watch.since(start, "front") if v[0] != target.hwnd]
            what = f"down {'+'.join(downs)}, up {'+'.join(ups)}"
            if not check(f"silent hold, {what}: no Start menu", not front, front or ""): shot(f"start menu {what}"); chord("esc"); time.sleep(.5)
    time.sleep(2); check("silent holds write nothing", target.text() == "" and len(history()) == rows, repr(target.text())); check("silent holds: the app is still running", app.running())


def step(run, *args, **how):
    try: return run(*args, **how)
    except Exception as e: check(f"{getattr(run, '__name__', run)} {args[0] if args and isinstance(args[0], str) else ''} ran to its end", False, f"{type(e).__name__}: {e}"); traceback.print_exc(); shot(f"error {len(checks)}")


def welcome():
    """A new Windows 11 first asks about privacy, over the whole screen. Answer it."""
    for i in range(5):
        f = in_front(); say(f"in front: {f and f[1:]}")
        if os.environ.get("RUNNER_ARCH") != "ARM64" or f and re.search("explorer|Terminal|conhost|cmd|hosted", f[3], re.I): return
        click(867, 656); time.sleep(3); shot(f"welcome {i}")


ALLOWED = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def microphone_is(value):
    """Windows' own switch: Settings, Privacy, Microphone, "Let desktop apps access your microphone"."""
    for x in (ALLOWED, ALLOWED + r"\NonPackaged"): begin(f'reg.exe add "HKCU\\{x}" /v Value /t REG_SZ /d {value} /f', 60)


def settings(**new):
    cfg = DATA / "config.json"; c = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
    c.update(new); DATA.mkdir(parents=True, exist_ok=True); cfg.write_text(json.dumps(c, indent=2), encoding="utf-8")


def new_computer(sound=True):
    """Everything up to the installed app. Returns it, not started yet."""
    global person, DATA, LOG
    say(ps("$o=Get-CimInstance Win32_OperatingSystem;$c=Get-CimInstance Win32_Processor;\"$($o.Caption) build $($o.BuildNumber), $($c.Name), $($c.NumberOfLogicalProcessors) threads\""))
    say("Notepad from the Store: " + (ps("(Get-AppxPackage -AllUsers Microsoft.WindowsNotepad).PackageFullName") or "no") + "; winget: " + (ps("(Get-Command winget -ErrorAction SilentlyContinue).Source") or "no")); step(welcome)
    for h in windows():
        if label(h, u.GetClassNameW) in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"): u.ShowWindow(h, 6)      # the runner's own window
    prepare()
    if sound: step(microphone)
    setup = FILES / "Rekounts-Setup.exe"; want = dict(reversed(x.split()) for x in (FILES / "SHA256SUMS.txt").read_text().splitlines())[setup.name]; have = hashlib.sha256(setup.read_bytes()).hexdigest()
    check("this is the installer of the release", have == want, have[:16])
    if PART not in ("administrator", "nowhere", "privacy"):
        person = Person(); microphone_is("Allow")
    DATA = home() / "AppData/Roaming/Rekounts"; LOG = DATA / "logs/rekounts.log"
    shutil.copy(setup, SHARED); t = time.time(); code = begin(f'"{SHARED / setup.name}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART', 300)
    check("an ordinary user can install it, without administrator rights" if person else "installs", code == 0 and (home() / "AppData/Local/Programs/Rekounts/Rekounts.exe").is_file(), f"exit {code}, {time.time() - t:.0f} s")
    exe = home() / "AppData/Local/Programs/Rekounts/Rekounts.exe"; root = f"HKEY_USERS\\{person.sid}" if person else "HKEY_CURRENT_USER"
    version = ps(f"(Get-ItemProperty 'Registry::{root}\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*' | ?{{$_.DisplayName -like 'Rekounts*'}}).DisplayVersion"); say(f"Windows' list of installed apps says: Rekounts {version}; the program itself: " + (ps(f"(Get-Item '{exe}').VersionInfo.FileVersion") or "no version written in it"))
    if os.environ.get("RELEASE"): check("the installed version is " + os.environ["RELEASE"], version.strip() == os.environ["RELEASE"].lstrip("v"), version)
    return App()


def in_use(*targets):
    opened = [step(t().open) for t in targets]
    for x in filter(None, opened): pid = w.DWORD(); u.GetWindowThreadProcessId(x.hwnd, ctypes.byref(pid)); say(f"   {x.name}: started by {owner(pid.value)}")
    if not all(opened): raise RuntimeError("a program for the test did not open")
    return opened


def nano(app):
    settings(model="cohere-nano", language="en"); log = app.start("Nano")
    return check("Nano is the model in use", (DATA / "models/cohere-nano/encoder-model.int8.onnx").is_file() and "falling back" not in log and "using installed" not in log)


def user():
    app = new_computer(); app.start("standard model"); notepad, edge = in_use(Notepad, Edge)
    step(dictation, "Notepad", app, notepad, "jfk", JFK, "09171234567")
    step(dictation, "web page", app, edge, "physics", PHYSICS, "Old text: keep me! Ñandú 50%")
    step(two_in_a_row, "two in a row", app, notepad, "jfk", JFK, "physics", PHYSICS)
    app.stop(); nano(app); step(dictation, "Nano, Notepad", app, notepad, "jfk", JFK, "09171234567")


def habits():
    """What people do besides one tidy dictation."""
    app = new_computer(); app.start("standard model"); notepad, window = in_use(Notepad, Window)
    step(change_window, app, notepad, window)
    step(dictation, "after that, as usual", app, notepad, "physics", PHYSICS, "09171234567")
    step(dictation, "hands-free, ended with a click on the tick", app, notepad, "jfk", JFK, "09171234567", talk=end_with_button); step(cancel, app, notepad)
    step(dictation, "a phone number is dictated", app, window, "number", NUMBER, "5"); step(start_menu, app, notepad); step(start_again, app)
    step(dictation, "after the second start", app, window, "physics", PHYSICS, "5")


def end_with_button(clip, picture=None):
    """Tap twice, talk, then click on the tick in the pill."""
    t = {"pressed": time.time()}; tap(); time.sleep(.08); tap(); time.sleep(.6); play(clip); time.sleep(length(clip) * .6)
    if picture: shot(picture)
    time.sleep(length(clip) * .4 + .7); click(596, 692); t["released"] = time.time(); return t


def cancel(app, target):
    """Tap twice, talk, then click on the cross in the pill: nothing may be written."""
    say("----- cancelled with the cross"); watch.target = target; target.clear(); copy("before"); had = clipboard(); target.focus(); rows, start, start_log = len(history()), time.time(), LOG.stat().st_size
    tap(); time.sleep(.08); tap(); time.sleep(.6); play("jfk"); time.sleep(5); click(428, 692); time.sleep(.4); shot("cancelled"); winsound.PlaySound(None, 0); time.sleep(6); front = {v[1:] for _, v in watch.since(start, "front") if v[0] != target.hwnd}
    check("cancelled with the cross: nothing is written", target.text() == "" and len(history()) == rows and clipboard() == had, f"{target.text()!r}, {history()[rows:]}"); check("cancelled with the cross: the program stays in front, the app is still running", not front and app.running(), front or "")
    for x in app.log(start_log).splitlines(): say("   log: " + x[:330])


def start_again(app):
    """People click on the icon again when they do not see a window."""
    say("----- started a second time"); start_log = LOG.stat().st_size; app.click_entry(); time.sleep(8); shot("started a second time")
    n = subprocess.run(["tasklist", "/fi", "imagename eq Rekounts.exe", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace").stdout.count("Rekounts.exe")
    check("started a second time: still one app, the first one", n == 1 and app.running(), f"{n} running")
    for x in app.log(start_log).splitlines(): say("   log: " + x[:330])


def browsers():
    app = new_computer(); app.start("standard model")
    for T in (Chrome, Firefox):
        t = step(T().open); shot(T.name)
        if t: step(dictation, T.name, app, t, "jfk", JFK, "09171234567")


def change_window(app, first, second):
    """Begin in one program, click into another one while talking: the words belong where the cursor is at the end."""
    say("----- the window is changed while talking"); first.clear(); watch.target = second; second.clear(); copy("before"); first.focus(); rows = len(history()); start_log = LOG.stat().st_size
    helper = threading.Timer(6, second.focus, kwargs={"end": False}); helper.start(); t = hold("jfk"); got = wait_text(t["pressed"]); text = second.text(); shot("window changed")
    check("window changed while talking: the words arrive where the cursor is at the end", like(text, JFK) >= .9 and first.text() == "", f"{second.name}: {text!r}, {first.name}: {first.text()!r}"); check("window changed: in History", [r[:2] for r in history()[rows:]] == [(text, 1)], history()[rows:])
    for x in app.log(start_log).splitlines(): say("   log: " + x[:330])


def nowhere():
    """No text field at all: the desktop is in front. The desktop of this computer belongs to an administrator, so Rekounts runs as one here too."""
    app = new_computer(); app.start("as administrator"); notepad, = in_use(Notepad)
    say("----- no text field: the desktop is in front"); copy("before"); had = clipboard(); chord("win", "d"); time.sleep(1.5); f = in_front(); say(f"in front: {f}"); rows, start_log = len(history()), LOG.stat().st_size
    check("set-up: the desktop is in front", f and f[1] in ("Progman", "WorkerW"), f); t = hold("jfk", picture="no text field 1 talking"); wait("the end of it", lambda: "dictation timing" in app.log(start_log), 45); shot("no text field 2 after"); time.sleep(2); new = history()[rows:]
    check("no text field: the words are kept in History", len(new) == 1 and like(new[0][0], JFK) >= .9 and new[0][1] == 0, new); check("no text field: the clipboard is as before", clipboard() == had); check("no text field: the app says so and keeps running", "No text field was focused" in app.log(start_log) and app.running())
    for x in app.log(start_log).splitlines(): say("   log: " + x[:330])
    step(dictation, "after that, as usual", app, notepad, "physics", PHYSICS, "09171234567")


for name, result, *args in (("CreateDesktopW", w.HANDLE, w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID), ("OpenInputDesktop", w.HANDLE, w.DWORD, w.BOOL, w.DWORD), ("SetThreadDesktop", w.BOOL, w.HANDLE), ("SwitchDesktop", w.BOOL, w.HANDLE)):
    f = getattr(u, name); f.restype, f.argtypes = result, args


def on_another_desktop(action):
    """Windows shows its lock screen (Win+L) and its administrator question on a desktop of their own.
    What happens on the keyboard there is not seen by programs on the normal desktop. The same here, with a desktop of ours."""
    problem = []
    def work():
        try:
            normal = u.OpenInputDesktop(0, False, 0x10000000); other = u.CreateDesktopW("e2e", None, None, 0, 0x10000000, None)
            if not (normal and other and u.SetThreadDesktop(other) and u.SwitchDesktop(other)): raise ctypes.WinError(ctypes.get_last_error())
            try: time.sleep(.6); action(); time.sleep(.4)
            finally: u.SwitchDesktop(normal)
        except Exception as e: problem.append(e)
    t = threading.Thread(target=work); t.start(); t.join(); time.sleep(.8)
    if problem: raise problem[0]


def held(name): return bool(u.GetAsyncKeyState({"win": 0x5B, "ctrl": 0x11}[name]) & 0x8000)


def lost_key():
    """The Windows key goes down here and up on the lock screen. Afterwards somebody uses ordinary Ctrl shortcuts, while people talk in the room."""
    app = new_computer(); app.start("standard model"); notepad, = in_use(Notepad); watch.target = notepad
    def shortcuts(name, before):
        """Ctrl+A, Ctrl+C, five seconds of talk nearby, Ctrl+End. Nobody touches the hotkey."""
        say(f"----- {name}"); notepad.clear(); copy("before"); notepad.focus(); time.sleep(1); rows, start_log = len(history()), LOG.stat().st_size; before(); notepad.focus(end=False); say(f"   Windows says: Win held {held('win')}, Ctrl held {held('ctrl')}")
        chord("ctrl", "a"); time.sleep(.1); chord("ctrl", "c"); play("second"); time.sleep(3); shot(f"{name} 1 during"); time.sleep(max(0, length("second") - 2.4)); chord("ctrl", "end"); time.sleep(8); shot(f"{name} 2 after")
        log = app.log(start_log); new = history()[rows:]
        ok = check(f"{name}: ordinary Ctrl shortcuts do not start a recording", "Processing audio" not in log and not new and not notepad.text(), f"written into Notepad: {notepad.text()!r}, new in History: {new}")
        for x in log.splitlines(): say("   log: " + x[:330])
        return ok
    def lock(): key("win"); time.sleep(.15); on_another_desktop(lambda: key("win", False))
    step(shortcuts, "nothing special before", lambda: None)
    step(shortcuts, "Win released on the lock screen", lock)
    step(shortcuts, "right after that once more", lambda: None)
    def tap_win(): chord("win"); time.sleep(1.5); chord("esc"); time.sleep(.5)
    step(shortcuts, "after the Windows key was tapped", tap_win)
    step(dictation, "after that, as usual", app, notepad, "physics", PHYSICS, "09171234567")
    lock(); step(dictation, "straight after another lock", app, notepad, "physics", PHYSICS, "09171234567")


def press(name, seconds):
    """This key was pressed last and stays down. After half a second it repeats, as on a real keyboard."""
    end = time.perf_counter() + seconds; again = time.perf_counter() + .5
    while time.perf_counter() < end:
        if time.perf_counter() >= again: key(name); again = time.perf_counter() + .033
        time.sleep(.002)


def both(first, lead, seconds, up_first, trail):
    """Both keys of the hotkey: `lead` seconds apart, then held, then let go `trail` seconds apart. Returns how long both were down, as it really was."""
    last = "win" if first == "ctrl" else "ctrl"; key(first); press(first, lead); key(last); a = time.perf_counter(); press(last, seconds); key(up_first, False); b = time.perf_counter()
    time.sleep(trail); key("win" if up_first == "ctrl" else "ctrl", False); return b - a


HOLD, DOUBLE, SINGLE = "IDLE HOLD_PENDING IDLE", "IDLE HOLD_PENDING TAP_WAIT HF_ARMING HANDS_FREE STOP_WAIT IDLE", "IDLE HOLD_PENDING TAP_WAIT IDLE"


def debug_log(): begin('reg.exe add "HKCU\\Environment" /v REKOUNTS_LOG_LEVEL /t REG_SZ /d DEBUG /f', 60)      # the app then writes every step of a gesture into its log


def understood(log):
    """The gestures the app saw: one chain of steps each, from resting back to resting."""
    got, path = [], []
    for a, b in re.findall(r"gesture: (\w+) -> (\w+)", log):
        path += [b] if path else [a, b]
        if b == "IDLE": got.append(" ".join(path)); path = []
    return got + ([" ".join(path) + " (never came to an end)"] if path else [])


def busy():
    """Double taps while the app has something else to do: still writing the last dictation, or waiting for a slow microphone."""
    app = new_computer(); debug_log(); app.start("standard model"); notepad, = in_use(Notepad)
    for gap in (.05, .2, .5, 1, 1.6):
        name, start_log = f"double tap {gap} s after a dictation", LOG.stat().st_size
        step(two_in_a_row, name, app, notepad, "physics", PHYSICS, "second", SECOND, talk=talk_hands_free, gap=gap); got = understood(app.log(start_log)); check(f"{name}: understood as a hold and a double tap", got == [HOLD, DOUBLE], got)
    step(slow_microphone, app, notepad)


blocked, others = [], []         # was the clipboard really closed to everybody else; the threads of the other program
u.CreateWindowExW.restype, u.CreateWindowExW.argtypes = w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HANDLE, w.HANDLE, w.LPVOID]
u.SetClipboardData.restype, u.SetClipboardData.argtypes = w.HANDLE, [w.UINT, w.HANDLE]; k.GlobalAlloc.restype, k.GlobalAlloc.argtypes = w.HANDLE, [w.UINT, ctypes.c_size_t]
def occupy(seconds, new=None, copies_after=0):
    """As another program does: open it, read everything (or copy something new `copies_after` seconds later), close it after `seconds`. Returns as soon as it is open.
    It takes a window of its own: Windows lets two programs in at the same time if neither of them names one, and the app does not."""
    is_open = threading.Event()
    def work():
        mine = u.CreateWindowExW(0, "Static", "e2e", 0, 0, 0, 0, 0, w.HWND(-3), None, None, None)
        while not u.OpenClipboard(mine): time.sleep(.001)
        is_open.set(); end = time.perf_counter() + seconds
        if new:
            time.sleep(copies_after); data = (new + "\0").encode("utf-16-le"); h = k.GlobalAlloc(2, len(data)); ctypes.memmove(k.GlobalLock(h), data, len(data)); k.GlobalUnlock(h); u.EmptyClipboard(); u.SetClipboardData(13, h)
        else:
            kind, before = 0, u.GetClipboardSequenceNumber()
            while kind := u.EnumClipboardFormats(kind): u.GetClipboardData(kind)
            if u.GetClipboardSequenceNumber() != before: say("   (reading alone changed the clipboard's number)")
        time.sleep(max(0, end - time.perf_counter())); u.CloseClipboard(); u.DestroyWindow(mine)
    others.append(threading.Thread(target=work)); others[-1].start(); is_open.wait(5); got_in = u.OpenClipboard(None); blocked.append(not got_in)
    if got_in: u.CloseClipboard()


def carry_on():
    """Another program holds the clipboard just when the app wants to write, and the person does not wait for that: they begin the next dictation, click into another window, or copy something new."""
    app = new_computer(); debug_log(); app.start("standard model"); notepad, other = in_use(Notepad, Window); table, NEW = [], "something new, 42"
    NEXT, ELSEWHERE, COPIES, BOTH = "the next dictation begins", "another window is clicked", "something new is copied", "the next dictation begins, and something new is copied during it"
    for what, after, seconds in ((NEXT, .3, 0), (NEXT, .05, .1), (NEXT, .15, .3), (NEXT, .3, .6), (NEXT, .3, .9), (ELSEWHERE, .5, 0), (ELSEWHERE, .05, .1), (ELSEWHERE, .05, .3), (ELSEWHERE, .2, .6), (ELSEWHERE, .3, .9), (COPIES, .4, .5), (BOTH, .3, .6)):
        name, speaks = f"clipboard busy for {seconds} s, after {after} s {what}", what in (NEXT, BOTH); say(f"----- {name}"); other.clear(); watch.target = notepad; notepad.clear(); copy("09171234567"); had, rows = clipboard(), len(history())
        for _ in range(4):                                                                    # something the last case has opened may still be in front
            if notepad.focus(): break
            chord("esc"); time.sleep(.6)
        time.sleep(.2); check(f"set-up: {name}: Notepad is in front at the start", u.GetForegroundWindow() == notepad.hwnd); start, start_log = time.time(), LOG.stat().st_size; blocked.clear(); others.clear()
        hold("second"); time.sleep(.1); key("ctrl"); key("win"); time.sleep(6)                # the words are ready, but the app waits as long as the hotkey is held (a silent dictation); it goes on within 10 ms after the keys are up
        if seconds: occupy(seconds, *((NEW, after) if what == COPIES else ()))
        free = time.time() + seconds; key("win", False); key("ctrl", False); up_at = time.time(); time.sleep(after)
        if what == BOTH: later = threading.Timer(4, occupy, (.02, NEW)); others.append(later); later.start()
        if speaks: hold("jfk", picture=f"{name} 1 talking")
        elif what == ELSEWHERE: other.focus(end=False)
        [t.join(20) for t in list(others)]; end = time.time() + 25
        while speaks and len(history()) - rows < 2 and time.time() < end: time.sleep(.2)      # not by counting changes: typed text comes in several steps
        wait_text(start, limit=6); time.sleep(1.5); shot(f"{name} 2 after")
        text, wrong, new, log, now = notepad.text(), other.text() or "", history()[rows:], app.log(start_log), clipboard(); there = copied(); front = [(t - up_at, v[1:]) for t, v in watch.since(start, "front") if v[0] != notepad.hwnd]
        for x in log.splitlines(): say("   log: " + x[:260])
        say(f"   the clipboard was free again after {free - up_at:.2f} s; the field changed after " + ", ".join(f"{t - up_at:.2f} s" for t, _ in texts(start)) + "; in front other than Notepad: " + (", ".join(f"after {t:.2f} s {v}" for t, v in front) or "nothing")); say(f"   gestures: {understood(log)}"); say(f"   History: {new}")
        check(f"set-up: {name}: nobody else could open it then", blocked[:1] == ([True] if seconds else []), blocked or "not busy"); in_history = [like(r[0], SECOND) >= .8 for r in new]
        if speaks:
            arrived = check(f"{name}: both texts arrive, in order", like(text, SECOND + " " + JFK) >= .85, repr(text)); check(f"{name}: the next dictation is recorded to its end", any(like(r[0], JFK) >= .9 for r in new), new); check(f"{name}: nothing opens (Win+Ctrl+V)", not front, front or "")
        elif what == COPIES: arrived = check(f"{name}: the words arrive", like(text, SECOND) >= .8, repr(text))
        else:
            if seconds > .2: check(f"set-up: {name}: it came to the front before the clipboard was free", front and front[0][0] < free - up_at, front)
            if not seconds: check(f"{name}: the words arrive in Notepad", like(text, SECOND) >= .8, repr(text))
            arrived = check(f"{name}: nothing is written into the other window", not wrong, repr(wrong)); check(f"{name}: the text is in History", any(in_history), f"Notepad {text!r}, History {new}")
        kept = check(f"{name}: " + ("the new text stays" if what in (COPIES, BOTH) else "what was copied is still there"), there.strip() == NEW if what in (COPIES, BOTH) else now == had, f"on the clipboard: {there!r}"); table.append((seconds, f"{after} s: {what}", "yes" if arrived else "NO", "kept" if kept else "LOST"))
    say("   clipboard busy for | the person after | the words are where they belong | copied text"); [say("   " + " | ".join(map(str, x))) for x in table]


OLD = "09171234567"                                  # what the person had copied before
BACK_AFTER = .2 if os.environ.get("RELEASE") in ("v0.5.0", "v0.5.1", "v0.5.2") else 1.0       # the app puts that back so many seconds after it has pasted, if nobody touches a key


def words_ready():
    """Says something and holds the hotkey again, silently. The words get ready, but the app waits with them as long as the keys are down. It goes on within 10 ms after let_go()."""
    hold("second"); time.sleep(.1); key("ctrl"); key("win"); time.sleep(6)


def let_go(): key("win", False); key("ctrl", False); return time.time()


def own_paste(gap):
    """The person presses Ctrl+V: V comes `gap` seconds after Ctrl."""
    key("ctrl"); time.sleep(gap); key("v"); time.sleep(.03); key("v", False); time.sleep(.03); key("ctrl", False)


def right_click(x, y):
    u.SetCursorPos(int(x), int(y)); time.sleep(.05)
    for flag in (8, 16):
        i = INPUT(type=0); i.u.mi = MI(0, 0, 0, flag, 0, 0); u.SendInput(1, ctypes.byref(i), ctypes.sizeof(i)); time.sleep(.06)


def begin_case(name, target, *more):
    """Empty fields, OLD on the clipboard, `target` in front. Returns what is needed afterwards."""
    say(f"----- {name}")
    for x in (*more, target): x.clear()
    watch.target = target; copy(OLD); had, rows = clipboard(), len(history()); blocked.clear(); others.clear()
    for _ in range(4):
        if target.focus(): break
        chord("esc"); time.sleep(.6)
    time.sleep(.2); check(f"set-up: {name}: {target.name} is in front at the start", u.GetForegroundWindow() == target.hwnd); return had, rows, time.time(), LOG.stat().st_size


def tell(app, start_log):
    log = app.log(start_log)
    for x in log.splitlines():
        if "INFO faster_whisper" not in x: say("   log: " + x[:260])
    return log


def arrived(target, limit=30):
    """The moment the first words are in the field."""
    end = time.time() + limit
    while not target.text():
        if time.time() > end: raise TimeoutError(f"no words in {target.name} after {limit} s")
        time.sleep(.005)
    return time.time()


def slow_program():
    """The program somebody dictates into is busy when the app pastes, and reads the clipboard later. What was copied before must not come back too early: then it would be pasted instead of the words."""
    app = new_computer(); app.start("standard model"); window, notepad = in_use(Window, Notepad); table = []; late = Path(str(window.file) + ".late")
    nt = ctypes.WinDLL("ntdll"); nt.NtSuspendProcess.argtypes = nt.NtResumeProcess.argtypes = [w.HANDLE]; nt.RtlAdjustPrivilege(20, 1, 0, ctypes.byref(ctypes.c_byte()))      # the program belongs to the other user
    pid = w.DWORD(); u.GetWindowThreadProcessId(notepad.hwnd, ctypes.byref(pid)); process = k.OpenProcess(0x0800, False, pid.value)
    if not process: raise ctypes.WinError(ctypes.get_last_error())
    for target, slow, goes_on in [(window, x, False) for x in (0, .3, .6, .9)] + [(notepad, x, False) for x in (0, .3, .6, .9)] + [(window, .6, True)]:
        name = f"{target.name} is {slow} s late" + (", and the next dictation begins 0.3 s after the first" if goes_on else ""); late.write_text(str(slow if target is window else 0)); had, rows, start, start_log = begin_case(name, target)
        words_ready()
        if target is notepad and slow and nt.NtSuspendProcess(process): raise RuntimeError("Windows did not stop Notepad")
        up_at = let_go()
        if target is notepad and slow: time.sleep(slow); nt.NtResumeProcess(process)
        if goes_on:
            time.sleep(.3); hold("jfk"); end = time.time() + 25
            while len(history()) - rows < 2 and time.time() < end: time.sleep(.2)
        wait_text(start, limit=8); time.sleep(1.5); text, now = target.text() or "", clipboard(); there = copied(); shot(name); tell(app, start_log)
        say("   the field changed after " + ", ".join(f"{t - up_at:.2f} s" for t, _ in texts(start))); right = check(f"{name}: the words arrive", like(text, SECOND + (" " + JFK if goes_on else "")) >= .8, repr(text)); check(f"{name}: what was copied before is not written", OLD not in text, repr(text))
        kept = check(f"{name}: what was copied is still there", now == had, f"on the clipboard: {there!r}"); table.append((target.name, slow, "the next dictation begins" if goes_on else "-", "the words" if right else ("WHAT WAS COPIED BEFORE" if OLD in text else repr(text)), "kept" if kept else "LOST"))
    late.write_text("0"); say("   program | late by | meanwhile | written into it | copied text"); [say("   " + " | ".join(map(str, x))) for x in table]


def own_pastes():
    """The person pastes something themselves, soon after a dictation or while the app is still waiting for the clipboard. They must get what they had copied, never the words a second time."""
    app = new_computer(); app.start("standard model"); notepad, other = in_use(Notepad, Window); table = []
    def judge(name, notepad_text, other_text, had, new, want_old):
        """want_old: how often what was copied may be there, in the window where Ctrl+V was pressed."""
        now = clipboard(); there = copied(); words = notepad_text.replace(OLD, ""); elsewhere = other_text is not None; got = (other_text if elsewhere else notepad_text).count(OLD); in_history = any(like(r[0], SECOND) >= .8 for r in new)
        once = check(f"{name}: the words are there once" + (", or only in History" if elsewhere else ""), like(words, SECOND) >= .85 or (elsewhere and not words.strip() and in_history), repr(notepad_text))
        if elsewhere: once = check(f"{name}: the words are not in the other window", not other_text.replace(OLD, "").strip(), repr(other_text)) and once
        old = check(f"{name}: Ctrl+V gives what was copied before", got in want_old, f"{got} times, Notepad {notepad_text!r}" + (f", other window {other_text!r}" if elsewhere else "")); kept = check(f"{name}: what was copied is still there", now == had, f"on the clipboard: {there!r}")
        table.append((name, "right" if once else "WRONG", f"{got} times" + ("" if old else " WRONG"), "kept" if kept else "LOST"))
    for after, gap in ((.3, .06), (.5, .03), (.8, .1)):
        name = f"Ctrl+V {after} s after the words arrived"; had, rows, start, start_log = begin_case(name, notepad); hold("second"); at = arrived(notepad); time.sleep(max(0, at + after - time.time())); own_paste(gap)
        time.sleep(2.5); shot(name); tell(app, start_log); judge(name, notepad.text(), None, had, history()[rows:], (1,))
    for after in (.05, .4):
        name = f"right click {after} s after the words arrived, then Paste in the menu"; had, rows, start, start_log = begin_case(name, other); hold("second"); at = arrived(other); time.sleep(max(0, at + after - time.time())); right_click(*other.middle())
        time.sleep(.35); shot(f"{name} 1 menu"); chord("p"); time.sleep(2.5); shot(name); tell(app, start_log); judge(name, other.text() or "", None, had, history()[rows:], (1,))
    for seconds, elsewhere, middle in ((.3, False, False), (.6, False, False), (.9, False, False), (.6, False, True), (.3, True, False), (.6, True, False), (.9, True, False)):
        name = f"clipboard busy for {seconds} s, Ctrl+V " + ("in the middle of it" if middle else "just as it gets free") + (" in another window" if elsewhere else ""); had, rows, start, start_log = begin_case(name, notepad, other)
        words_ready(); occupy(seconds); free = time.time() + seconds; up_at = let_go()
        if elsewhere: time.sleep(.05); u.SetForegroundWindow(other.hwnd)
        time.sleep(max(0, (up_at + .1 if middle else free - .1) - time.time())); own_paste(.05 if middle else .15); [t.join(20) for t in list(others)]           # Ctrl goes down before the clipboard is free, V right after
        time.sleep(4); shot(name); tell(app, start_log); say("   Notepad changed after " + (", ".join(f"{t - up_at:.2f} s" for t, _ in texts(start)) or "-")); check(f"set-up: {name}: nobody else could open it then", blocked == [True], blocked)
        judge(name, notepad.text(), (other.text() or "") if elsewhere else None, had, history()[rows:], (0, 1) if middle else (1,))
    say("   when | the words | what was copied, pasted by the person | copied text"); [say("   " + " | ".join(map(str, x))) for x in table]


def new_copies():
    """Somebody copies something new at the worst moment. It has to stay on the clipboard, and the words still arrive."""
    app = new_computer(); app.start("standard model"); notepad, = in_use(Notepad); table, NEW = [], "something new, 42"
    def in_between(hits):
        """Waits until the app has opened the clipboard, and gets in the moment the app closes it: after it has saved the old content, before it puts the words there."""
        mine = u.CreateWindowExW(0, "Static", "e2e", 0, 0, 0, 0, 0, w.HWND(-3), None, None, None); seen, end = u.GetClipboardSequenceNumber(), time.perf_counter() + 5
        while time.perf_counter() < end and u.OpenClipboard(mine):
            u.CloseClipboard(); pause = time.perf_counter() + .00004
            while time.perf_counter() < pause: pass
        while time.perf_counter() < end and not u.OpenClipboard(mine): pass
        early = u.GetClipboardSequenceNumber() == seen; hits.append(early)                 # False: the words are on it already, there was no moment in between
        if early: data = (NEW + "\0").encode("utf-16-le"); h = k.GlobalAlloc(2, len(data)); ctypes.memmove(k.GlobalLock(h), data, len(data)); k.GlobalUnlock(h); u.EmptyClipboard(); u.SetClipboardData(13, h); time.sleep(.03)
        u.CloseClipboard(); u.DestroyWindow(mine)
    for seconds, after in ((.3, .25), (.9, .8), (0, 1), (0, 2), (0, 3), (0, 4)):
        name = f"clipboard busy for {seconds} s, something new is copied after {after} s" if seconds else f"something new is copied between saving and pasting, try {after}"; had, rows, start, start_log = begin_case(name, notepad); hits = []
        words_ready()
        if seconds: occupy(seconds, NEW, after)
        else: others.append(threading.Thread(target=in_between, args=(hits,))); others[-1].start(); time.sleep(.05)
        up_at = let_go(); [t.join(20) for t in list(others)]; wait_text(start, limit=8); time.sleep(1.5); text, there = notepad.text(), copied().strip(); shot(name); tell(app, start_log)
        copied_new = bool(seconds) or hits == [True]; say(f"   the field changed after " + ", ".join(f"{t - up_at:.2f} s" for t, _ in texts(start)) + ("" if copied_new else f"; there was no moment in between, so nothing new was copied {hits}"))
        right = check(f"{name}: the words arrive", like(text, SECOND) >= .8, repr(text)); kept = check(f"{name}: " + ("the new text stays" if copied_new else "what was copied is still there"), there == (NEW if copied_new else OLD), f"on the clipboard: {there!r}")
        table.append((name, "yes" if copied_new else "no moment for it", "the words" if right else repr(text), ("stays" if kept else "LOST") + f": {there!r}"))
    say("   when | was something new copied | written into Notepad | the clipboard afterwards"); [say("   " + " | ".join(map(str, x))) for x in table]


def quit_from_tray(app):
    """Right click on the app's symbol next to the clock, then Quit, the last entry. The symbol may be hidden behind an arrow there, so its message is sent as Windows sends it; the click on Quit is a real one."""
    found, pid = [], w.DWORD(); each = EACH(lambda h, _: found.append(h) or True); u.EnumWindows(each, 0)
    def of_app(h): u.GetWindowThreadProcessId(h, ctypes.byref(pid)); return pid.value == app.pid
    symbol = next(h for h in found if of_app(h) and "TrayIconMessageWindow" in label(h, u.GetClassNameW)); before = set(windows())
    u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]; u.PostMessageW(symbol, 0x8065, 500 | 200 << 16, 0x7B)
    try: menu = wait("the menu", lambda: next((h for h in windows() if h not in before and of_app(h) and "Popup" in label(h, u.GetClassNameW)), None), 5)
    except TimeoutError: shot("no menu"); say(f"   windows of the app: {[(label(h, u.GetClassNameW), label(h), bool(u.IsWindowVisible(h))) for h in found if of_app(h)]}"); raise
    r = w.RECT(); u.GetWindowRect(menu, ctypes.byref(r)); shot("menu of the app"); click(r.left + 40, r.bottom - 17); return f"{label(menu, u.GetClassNameW)} {r.right - r.left} x {r.bottom - r.top}"


def numbers():
    """Windows counts the changes of the clipboard. When exactly: as it is emptied and filled, or also when it is closed or read?"""
    mine = u.CreateWindowExW(0, "Static", "e2e", 0, 0, 0, 0, 0, w.HWND(-3), None, None, None); n = u.GetClipboardSequenceNumber
    data = "1\0".encode("utf-16-le"); h = k.GlobalAlloc(2, len(data)); ctypes.memmove(k.GlobalLock(h), data, len(data)); k.GlobalUnlock(h); wait("clipboard", lambda: u.OpenClipboard(mine), 5)
    a = n(); u.EmptyClipboard(); b = n(); u.SetClipboardData(13, h); c = n(); u.CloseClipboard(); d = n(); time.sleep(.5); e = n(); wait("clipboard", lambda: u.OpenClipboard(mine), 5); [u.GetClipboardData(x) for x in (13, 1, 7, 16)]; f = n(); u.CloseClipboard(); u.DestroyWindow(mine)
    say(f"the clipboard's number: before {a}, emptied {b}, filled {c}, closed {d}, 0.5 s later {e}, after all kinds of text were read {f}")


def quick():
    """The second text is ready within a second after the first. And: Quit right after a dictation."""
    step(numbers)
    app = new_computer(); nano(app); notepad, = in_use(Notepad)
    for first, want1, second, want2, gap in (("second", SECOND, "jfk", JFK, .05), ("jfk", JFK, "second", SECOND, .1), ("physics", PHYSICS, "second", SECOND, .15)):
        name, start = f"{first}, then {second} {gap} s later", time.time(); step(two_in_a_row, name, app, notepad, first, want1, second, want2, before=OLD, gap=gap); at = [t for t, _ in texts(start)]; say(f"   between the two texts: {at[1] - at[0]:.2f} s" if len(at) > 1 else "   not two texts"); time.sleep(1.5)
    for after in (0, .3, .6):
        name = f"Quit {after} s after the words arrived"
        if not app.running(): app.start(f"{name}: a new start")
        had, rows, start, start_log = begin_case(name, notepad); hold("second"); at = arrived(notepad); time.sleep(after); chosen = quit_from_tray(app); clicked = time.time()
        try: wait("the end of the app", lambda: not app.running(), 30); ended = time.time() - clicked
        except TimeoutError: ended = None
        now = clipboard(); there = copied(); text = notepad.text(); shot(name); tell(app, start_log); say(f"   the menu: {chosen}")
        if not check(f"{name}: the app ends by itself", ended is not None and app.end() == "0x0", f"{ended and round(ended, 2)} s after the click, which came {clicked - at:.2f} s after the words; exit code {app.end()}"): app.stop()
        check(f"{name}: the words are there once", like(text, SECOND) >= .85, repr(text)); check(f"{name}: what was copied before is back", now == had, f"on the clipboard: {there!r}")


def shared_clipboard():
    """Another program uses the clipboard just when the app needs it: once while the app saves what was copied, once while it puts that back.
    Do the words arrive, and is the copied text still there afterwards? If the other program copies something new, that has to stay."""
    app = new_computer(); app.start("standard model"); notepad, = in_use(Notepad); watch.target = notepad; table, NEW = [], "something new, 42"
    def while_saving(*how):
        """The words are ready, but the app waits with them as long as the hotkey is held for the next dictation (a silent one here). It goes on within 10 ms after the keys are up."""
        hold("second"); time.sleep(.1); key("ctrl"); key("win"); time.sleep(6)
        if how[0]: occupy(*how)
        key("win", False); key("ctrl", False)
    def after_the_paste(wait_, *how):
        def work():
            seen = u.GetClipboardSequenceNumber()
            while u.GetClipboardSequenceNumber() == seen: time.sleep(.001)
            time.sleep(wait_); occupy(*how)
        if how[0]: others.append(threading.Thread(target=work, daemon=True)); others[-1].start()
        hold("second")
    def while_putting_back(*how): after_the_paste(BACK_AFTER - .01, *how)
    def at_once(*how): after_the_paste(.06, *how)
    plan = [("saves", while_saving, (x,)) for x in (0, .1, .3, .8, 3)] + [("puts it back", while_putting_back, (x,)) for x in (0, .1, .3, .8, 3)]
    plan += [("puts it back, and something new is copied just before", while_putting_back, (.3, NEW)), ("puts it back, and something new is copied while it waits", while_putting_back, (.4, NEW, .3))]
    plan += [("has just pasted, as a clipboard manager does", at_once, (.05,))]
    for path, talk, how in plan:
        seconds, new = how[0], how[1:]; name = f"clipboard busy for {seconds} s while the app {path}"; say(f"----- {name}"); notepad.clear(); copy("09171234567"); had = clipboard(); notepad.focus(); start, start_log = time.time(), LOG.stat().st_size
        blocked.clear(); others.clear(); talk(*how); wait_text(start, limit=30); [t.join(20) for t in list(others)]; time.sleep(1.5); check(f"set-up: {name}: nobody else could open it then", blocked == ([True] if seconds else []), blocked or "not busy")
        text, now, log = notepad.text(), clipboard(), app.log(start_log); there = copied(); typed = "keystroke fallback" in log; told = bool(re.search("holding the clipboard|something new was copied|clipboard changed", log))
        for x in log.splitlines(): say("   log: " + x[:330])
        check(f"{name}: the words arrive", like(text, SECOND) >= .8, f"{'typed' if typed else 'pasted'}: {text!r}"); kept = there.strip() == NEW if new else now == had
        if (seconds, path) == (3, "puts it back"): check(f"{name}: the app gives up after a while and says so in its log", kept or told, f"on the clipboard: {there!r}")
        else: check(f"{name}: " + ("the new text stays" if new else "what was copied is still there"), kept, f"on the clipboard: {there!r}")
        table.append((seconds, path, "typed" if typed else "pasted", ("the new one" if new else "kept") if kept else "LOST", "yes" if told or typed else "no"))
    say("   busy for | while the app | words were | copied text | a word about it in the log"); [say("   " + " | ".join(map(str, x))) for x in table]


def slow_microphone(app, notepad):
    """Some Bluetooth headsets need a second or more until they record. Here Windows' sound service does not answer for that long.
    People do not wait for it: by then they have already tapped twice."""
    nt = ctypes.WinDLL("ntdll"); nt.NtSuspendProcess.argtypes = nt.NtResumeProcess.argtypes = [w.HANDLE]; nt.RtlAdjustPrivilege(20, 1, 0, ctypes.byref(ctypes.c_byte()))
    service = k.OpenProcess(0x0800, False, int(ps("(Get-CimInstance Win32_Service -Filter \"Name='Audiosrv'\").ProcessId")))
    if not service: raise ctypes.WinError(ctypes.get_last_error())
    watch.target = notepad; notepad.clear(); notepad.focus()
    for what, slow in [("double tap", x) for x in (.6, .8, 1, 1.5, 2)] + [("hold", x) for x in (.8, 1.5)]:
        name, start_log = f"{what}, the microphone needs {slow} s", LOG.stat().st_size; say(f"----- {name}")
        if nt.NtSuspendProcess(service): raise RuntimeError("Windows did not stop its sound service")
        resume = threading.Timer(slow, nt.NtResumeProcess, (service,)); resume.start()
        if what == "hold": both("ctrl", .05, slow + 2, "win", .05)
        else: tap(); time.sleep(.1); tap(); time.sleep(slow + 2); tap()
        resume.join(); time.sleep(3); log = app.log(start_log); got, sizes = understood(log), re.findall(r"dictation timing audio_s=([\d.]+)", log)
        at = [int(m) * 60 + int(s) + int(ms) / 1000 for m, s, ms in re.findall(r":(\d\d):(\d\d),(\d{3}) DEBUG \S+ combo: (?:down|up)", log)]; say(f"   the app came to the first release {at[1] - at[0]:.2f} s after the press" if len(at) > 1 else "   no press seen")
        for x in log.splitlines(): say("   log: " + x[:200])
        check(f"{name}: understood as what it was, exactly one recording", got == [HOLD if what == "hold" else DOUBLE] and len(sizes) == 1, f"{got}, recorded {sizes} s")
    check("slow microphone: nothing is written, no key is stuck, the app is still running", not notepad.text() and app.running() and not held("win") and not held("ctrl"), repr(notepad.text()))


def stress():
    """The hotkey 95 times in a row, never twice with the same timing, without a word. Every hold and every double tap has to start and end exactly one recording.
    The same order and the same timing in every run, so that two versions can be compared."""
    app = new_computer(); debug_log(); app.start("standard model"); notepad, = in_use(Notepad); watch.target = notepad; notepad.clear(); copy("before"); had = clipboard(); notepad.focus()
    def everything(): return "".join(f.read_text(encoding="utf-8", errors="replace") for f in (LOG.with_name(LOG.name + x) for x in (".3", ".2", ".1", "")) if f.exists())      # the app begins a new file at 1 MB
    r = random.Random(52); some = lambda: r.choice(("ctrl", "win")); plan = [("hold", some(), r.uniform(0, .15), r.uniform(.45, .9) if r.random() < .6 else r.uniform(.9, 2.5), some(), r.uniform(0, .12)) for _ in range(60)]
    plan += [("hold", first, lead, r.uniform(.6, 1.4), some(), r.uniform(0, .12)) for first in ("win", "ctrl") for lead in (.7, 1.0, 1.0, 1.0, 2.0)]
    plan += [("double", some(), r.uniform(0, .03), r.uniform(.04, .16), some(), r.uniform(0, .03), r.uniform(.06, .18), r.uniform(.5, 2)) for _ in range(20)] + [("single", some(), r.uniform(0, .03), r.uniform(.04, .16), some(), r.uniform(0, .03)) for _ in range(5)]
    r.shuffle(plan); rows, start_log, start, done = len(history()), len(everything()), time.time(), []; say(f"----- {len(plan)} times the hotkey")
    for what, first, lead, seconds, up_first, trail, *more in plan:
        try:
            t = time.perf_counter(); held_for = both(first, lead, seconds, up_first, trail); let_go = time.perf_counter() - trail; note = ""
            if what == "double":
                time.sleep(more[0]); gap = time.perf_counter() - let_go; tapped = both(first, lead, seconds, up_first, trail); time.sleep(more[1]); at = time.perf_counter(); both(first, lead, seconds, up_first, trail); note = f"second tap after {gap:.2f} s, "
                late = held_for > .3 or gap + lead > .27; length_ = at + lead - t - lead
            else: late = what == "single" and held_for > .3; length_ = held_for
            done.append(({"hold": HOLD, "double": DOUBLE, "single": SINGLE}[what], length_ if what != "single" else None, late, f"{what}: {first} first, the other {lead:.2f} s later, held {held_for:.2f} s, {note}{up_first} let go first"))
        finally:
            for n, code in (("win", 0x5B), ("ctrl", 0x11)):
                if u.GetAsyncKeyState(code) & 0x8000: key(n, False)
        if what == "single": time.sleep(.4)                                             # the app waits 0.3 s for a second tap
        time.sleep(r.uniform(.12, 1.2))
        if len(done) in (30, 60): shot(f"after {len(done)} times")
    say(f"   all done after {time.time() - start:.0f} s"); time.sleep(12); shot("after all of them"); log = everything()[start_log:]; got = understood(log)
    if not check("set-up: the app writes every step of a gesture into its log", got): return
    sizes = [float(x) for x in re.findall(r"dictation timing audio_s=([\d.]+)", log)]; wanted = [d for d in done if d[1] is not None]; slow = [d[3] for d in done if d[2]]
    say(f"   {len(sizes)} recordings for {len(wanted)} holds and double taps; asked for and recorded, in seconds: " + ", ".join(f"{a[1]:.2f}/{b:.2f}" for a, b in zip(wanted, sizes)))
    check("set-up: no tap came out too slow on this computer", not slow, slow or "")
    wrong = [f"{i}. {d[3]}: {g}" for i, (d, g) in enumerate(zip(done, got), 1) if d[0] != g]
    check(f"{len(done)} times the hotkey: the app understood each one as what it was", len(got) == len(done) and not wrong, f"{len(got)} understood" + "".join("\n        " + x for x in wrong[:12]))
    check(f"{len(wanted)} holds and double taps: exactly one recording each", len(sizes) == len(wanted), len(sizes))
    off = [f"{a[3]}: {a[1]:.2f} s, recorded {b:.2f} s" for a, b in zip(wanted, sizes) if not -.3 < b - a[1] < .1]; check("each recording is as long as the keys were down", len(sizes) == len(wanted) and not off, "; ".join(off[:6]))
    odd = [x for x in log.splitlines() if re.search(r"WARNING|ERROR|Traceback|dropped a key|healing", x)]; check("the app never had to repair the hotkey, and reports no error", not odd, "\n        ".join(odd[:12]))
    front = {v[1:] for _, v in watch.since(start, "front") if v[0] != notepad.hwnd}; check("nothing was written, nothing else came to the front, the clipboard is as before", not notepad.text() and len(history()) == rows and not front and clipboard() == had, f"{notepad.text()!r} {front or ''}")
    check("no key is stuck, the app is still running", app.running() and not held("win") and not held("ctrl"))
    step(dictation, "after that, as usual", app, notepad, "physics", PHYSICS, "09171234567")


CABLE = "CABLE Output (VB-Audio Virtual Cable)"


def plug_in():
    """The sound card made of software appears, as a headset does that is plugged in."""
    env = {n: v for n, v in os.environ.items() if n.upper() != "PSMODULEPATH"}      # else Windows' own PowerShell loads parts of the newer one, and unpacking fails
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "sound/windows/setup_sound.ps1"], capture_output=True, text=True, errors="replace", env=env)
    say("a sound card is plugged in: " + " ".join((r.stdout + r.stderr).split())[-400:]); microphone_is("Allow"); time.sleep(3)
    if not step(microphone): raise RuntimeError("the set-up has no working microphone, so the rest would say nothing about the app")


def late():
    """The app is there first and the microphone comes later. Then it is unplugged, and plugged in again as soon as the app has said that there is none."""
    app = new_computer(sound=False)
    if PART == "late-named": settings(microphone=CABLE)
    app.start("without a microphone"); notepad, = in_use(Notepad); watch.target = notepad
    def try_it(name, clip=None):
        start_log = LOG.stat().st_size; notepad.focus(); say(f"----- {name}"); hold(clip, silence=2, picture=f"{name} 1 talking"); time.sleep(1); shot(f"{name} 2 after"); time.sleep(6); lines = app.log(start_log).splitlines()
        for x in lines: say("   log: " + x[:330])
        check(f"{name}: the app is still running and writes nothing", app.running() and notepad.text() == "", repr(notepad.text())); return " ".join(lines)
    def says_so(name): log = try_it(name); check(f"{name}: the app says so in plain words", "No microphone found" in log, log[-300:])
    says_so("no microphone at all"); plug_in(); step(dictation, "microphone plugged in after the start", app, notepad, "jfk", JFK, "Copied before")
    mic = mics.default("in"); step(sounds_are_back, app, notepad, mic)
    notepad.focus(); say(f"unplugging {mic[4]}: {mics.unplug(mic[3])}"); time.sleep(1); notepad.clear(); says_so("microphone unplugged")
    step(at_once, app, notepad, mic); step(unplugged_while_talking, app, notepad, mic)
    if PART == "late-named": return
    app.stop(); app.start("started again, now with the microphone"); step(dictation, "after a new start of the app", app, notepad, "jfk", JFK, "Copied before")


def sounds_are_back(app, notepad, mic):
    """There was no loudspeaker when the app started, so its first sound failed. The virtual microphone hears what the loudspeaker plays: nothing as long as nobody touches the hotkey, the app's sounds when it is used."""
    notepad.clear(); notepad.focus(); quiet, heard = mics.level(mic[4]), []; t = threading.Thread(target=lambda: heard.append(mics.level(mic[4]))); t.start(); end = time.time() + 40
    while t.is_alive() and time.time() < end: hold(None, silence=.6); time.sleep(.5)
    t.join(5); time.sleep(4); check("the app's sounds are back once there is a loudspeaker", heard and heard[0] > max(.001, 30 * quiet), f"loudness before {quiet:.6f}, with the hotkey {heard}"); say("   " + " / ".join(x[:200] for x in app.log(0).splitlines() if "audio cue" in x))
    check("the sounds test itself wrote nothing", notepad.text() == "", repr(notepad.text()))


def at_once(app, notepad, mic):
    """Somebody reads "Connect one, then try again", and does just that within seconds."""
    name = "plugged in again at once"; say(f"----- {name}"); notepad.clear(); notepad.focus(); start_log = LOG.stat().st_size; a = hold(None); mics.plug_in(mic[3]); time.sleep(.3); b = hold("jfk", picture=f"{name} 1 talking")
    got = wait_text(b["pressed"], limit=20); shot(f"{name} 2 text"); log = app.log(start_log)
    for x in log.splitlines(): say("   log: " + x[:330])
    check(f"{name}: the first try still says that there is none", "No microphone found" in log, log[:200]); check(f"{name}: the second try, {b['pressed'] - a['pressed']:.1f} s after the first, works", got and like(notepad.text(), JFK) >= .9, repr(notepad.text())); stories.append((name, notepad.name, notepad.text()))


def unplugged_while_talking(app, notepad, mic):
    """The headset runs out of power in the middle of a dictation."""
    name = "unplugged while talking"; say(f"----- {name}"); notepad.clear(); notepad.focus(); start_log = LOG.stat().st_size; pull = threading.Timer(5, mics.unplug, (mic[3],)); pull.start(); t = hold("jfk", picture=f"{name} 1 talking"); pull.join()
    got = wait_text(t["pressed"], limit=20); shot(f"{name} 2 text"); log = app.log(start_log); text = notepad.text()
    for x in log.splitlines(): say("   log: " + x[:330])
    check(f"{name}: what was said before that is not lost", got and "fellow Americans" in text, repr(text)); check(f"{name}: the app is still running", app.running()); stories.append((name, notepad.name, text))
    mics.plug_in(mic[3]); step(dictation, "plugged in once more", app, notepad, "physics", PHYSICS, "Copied before")


def second_microphone():
    """The app starts with one microphone, and that one hears nothing. A second one is added and becomes Windows' default: from now on the words can only come from there."""
    app = new_computer(); cable, speaker = mics.default("in"), mics.default("out"); t = time.time()
    code = subprocess.run([str(next(Path("second").rglob("*.exe")).resolve()), "-i", "-h"], timeout=120).returncode; time.sleep(3); others = [e for e in mics.endpoints() if e[0] == "in" and e[1] == 1 and e[3] != cable[3]]; say(f"set-up of the other microphone: exit {code}, {time.time() - t:.0f} s: {[e[4] for e in others]}"); quiet = others[0]
    mics.make_default(speaker[3]); play("lecture"); a, b = mics.level(cable[4]), mics.level(quiet[4]); winsound.PlaySound(None, 0)
    if not check("set-up: one microphone hears the loudspeaker, the other one does not", a > .005 > .0005 > b, f"{cable[4]}: {a:.4f}, {quiet[4]}: {b:.4f}"): return
    for e in others[1:] + [cable]: mics.unplug(e[3])
    mics.make_default(quiet[3]); say(f"microphones now: {[e[4] for e in mics.endpoints() if e[0] == 'in' and e[1] == 1]}"); app.start("with one microphone"); notepad, = in_use(Notepad); watch.target = notepad
    def silent(name):
        say(f"----- {name}"); notepad.clear(); notepad.focus(); start_log = LOG.stat().st_size; hold("second", picture=f"{name} 1 talking"); time.sleep(6); log = app.log(start_log); shot(f"{name} 2 after")
        for x in log.splitlines(): say("   log: " + x[:330])
        check(f"{name}: a recording, but not a word", "dictation timing" in log and not notepad.text() and app.running(), repr(notepad.text()))
    def now(e): say(f"Windows' default is now {e[4]}: {mics.make_default(e[3])} {mics.default('in')[4]}")
    step(silent, "the first microphone, which hears nothing"); mics.plug_in(cable[3]); now(cable); step(dictation, "the second microphone, now the default", app, notepad, "jfk", JFK, "Copied before")
    now(quiet); step(silent, "the first one is the default again"); now(cable); step(dictation, "and the second one once more", app, notepad, "physics", PHYSICS, "Copied before")
    mics.unplug(cable[3]); say(f"the second one is unplugged, Windows' default is now {mics.default('in')[4]}"); step(silent, "the second one is gone, the first one takes over")


def privacy():
    """Windows' own switch, "Let desktop apps access your microphone", off and on again. For the user who is signed in here, an administrator:
    for a second user it had no effect."""
    app = new_computer(); app.start("standard model"); notepad, = in_use(Notepad); watch.target = notepad
    step(dictation, "microphone allowed", app, notepad, "jfk", JFK, "Copied before"); microphone_is("Deny"); time.sleep(3); notepad.clear()
    import sounddevice as sd; sd._terminate(); sd._initialize(); say("what a program sees now: " + (str(sd.query_devices()) or "no sound devices")); rows, start_log = len(history()), LOG.stat().st_size; notepad.focus()
    hold("second", picture="microphone switched off 1 talking"); time.sleep(1); shot("microphone switched off 2 after"); time.sleep(7); log = app.log(start_log); text = notepad.text()
    for x in log.splitlines(): say("   log: " + x[:330])
    if check("set-up: the switch works, nothing is heard", not text, repr(text)): check("microphone switched off: the app says something, writes nothing and keeps running", re.search("icrophone|No speech", log) and len(history()) == rows and app.running(), log[-300:])
    microphone_is("Allow"); time.sleep(11); step(dictation, "microphone allowed again", app, notepad, "jfk", JFK, "Copied before")
    app.stop(); app.start("started again"); step(dictation, "microphone allowed again, after a new start of the app", app, notepad, "jfk", JFK, "Copied before")


def long():
    """Three and a half minutes of a lecture in one go."""
    app = new_computer()
    if "nano" in PART: nano(app)
    else: app.start("standard model")
    notepad, = in_use(Notepad)
    step(dictation, "a long dictation", app, notepad, "lecture", LECTURE, "Copied before", enough=.0, patience=150); text = stories[-1][2] if stories else ""
    check("a long dictation: all of it is there", len(words(text)) > 350 and "conservation of mechanical energy" in text[:200], f"{len(words(text))} words")


def administrator_part():
    """Everything as administrator: Rekounts and the other programs. Windows allows that, so the words have to arrive here too."""
    app = new_computer(); app.start("as administrator"); notepad, edge = in_use(Notepad, Edge); pid = w.DWORD(); u.GetWindowThreadProcessId(notepad.hwnd, ctypes.byref(pid))
    check("set-up: both programs have administrator rights", administrator(app.pid) and administrator(pid.value), f"Rekounts {administrator(app.pid)}, Notepad {administrator(pid.value)}")
    step(dictation, "Notepad", app, notepad, "jfk", JFK, "09171234567"); step(dictation, "web page", app, edge, "physics", PHYSICS, "Old text: keep me! Ñandú 50%")


def main(): {"user": user, "habits": habits, "late": late, "late-named": late, "long": long, "long-nano": long, "browsers": browsers, "administrator": administrator_part, "nowhere": nowhere, "lost-key": lost_key, "stress": stress, "busy": busy, "shared-clipboard": shared_clipboard, "carry-on": carry_on, "slow-program": slow_program, "own-paste": own_pastes, "new-copy": new_copies, "quick": quick, "second-mic": second_microphone, "privacy": privacy}[PART]()


try: main()
except Exception as e: check("the test itself ran to its end", False, f"{type(e).__name__}: {e}"); traceback.print_exc()
finally:
    for f in (LOG, DATA / "history.db"):
        if f.exists(): (OUT / f.name).write_bytes(f.read_bytes())
    bad = [c for c in checks if not c[0]]; say(f"RESULT: {len(checks) - len(bad)} of {len(checks)} checks passed" + "".join(f"\n        FAIL {what}  [{detail[:300]}]" for _, what, detail in bad))
    (OUT / "results.json").write_text(json.dumps({"checks": checks, "texts": stories}, indent=1, ensure_ascii=False), encoding="utf-8")
    cell = lambda s: s.replace("|", "\\|").replace("\n", " ")[:400]
    with open(os.environ.get("GITHUB_STEP_SUMMARY", OUT / "summary.md"), "a", encoding="utf-8") as f:
        f.write(f"## {len(checks) - len(bad)} of {len(checks)} checks passed\n\n### What arrived in the other program\n\n| dictation | where | text |\n|---|---|---|\n" + "".join(f"| {cell(a)} | {cell(b)} | {cell(c)} |\n" for a, b, c in stories))
        f.write("\n### Every check\n\n| | check | detail |\n|---|---|---|\n" + "".join(f"| {'✅' if ok else '❌'} | {cell(a)} | {cell(b)} |\n" for ok, a, b in checks))
    sys.stdout.flush(); os._exit(bool(bad))
