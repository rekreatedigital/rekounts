"""Uses the real Rekounts installer on a computer that has never seen it. Throwaway check for one release.

usage: check.py fresh|upgrade <folder with the release files>
"""
import ctypes, hashlib, json, os, sqlite3, subprocess, sys, time, winreg, zipfile
from ctypes import wintypes
from pathlib import Path

NEW, OLD = "0.5.3", (sys.argv[3] if len(sys.argv) > 3 else "0.4.3")
FILES = Path(sys.argv[2]).resolve(); OUT = Path("out").resolve(); OUT.mkdir(exist_ok=True)
APP = Path(os.environ["LOCALAPPDATA"]) / "Programs/Rekounts"; EXE = APP / "Rekounts.exe"
DATA = Path(os.environ["APPDATA"]) / "Rekounts"; LOG = DATA / "logs/rekounts.log"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"; RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
failed = []


def check(what, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + what + (f"  [{detail}]" if detail != "" else ""), flush=True)
    if not ok: failed.append(what)


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def installed():
    found = []
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL) as root:   # missing on a new computer
        for i in range(winreg.QueryInfoKey(root)[0]):
            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                try: name = winreg.QueryValueEx(k, "DisplayName")[0]
                except OSError: continue
                if "rekounts" in name.lower(): found.append((winreg.QueryValueEx(k, "DisplayVersion")[0], winreg.QueryValueEx(k, "UninstallString")[0].strip('"')))
    return found


def startup_entry():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k: return winreg.QueryValueEx(k, "Rekounts")[0]
    except OSError: return None


def install(setup, *extra):
    t = time.time(); code = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={OUT / (Path(setup).stem + '.log')}", *extra], timeout=300).returncode
    return code, f"{time.time() - t:.0f} s"


def windows(pid):
    found = []; u = ctypes.windll.user32
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        p = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(h, b, 300); found.append(b.value)
        return True
    u.EnumWindows(each, 0); return found


def screenshot(name):
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $b=[Windows.Forms.SystemInformation]::VirtualScreen; $i=New-Object Drawing.Bitmap $b.Width,$b.Height; "
          f"$g=[Drawing.Graphics]::FromImage($i); $g.CopyFromScreen($b.Location,[Drawing.Point]::Empty,$b.Size); $i.Save('{OUT / (name + '.png')}')")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=60)


def start(name, limit=420):
    """Open the app like a person would and wait until it says it is ready."""
    before = LOG.stat().st_size if LOG.exists() else 0; t = time.time(); p = subprocess.Popen([str(EXE)]); text = ""
    while time.time() - t < limit and p.poll() is None and "Rekounts started" not in text:
        time.sleep(1); text = LOG.read_bytes()[before:].decode("utf-8", "replace") if LOG.exists() else ""
    took = time.time() - t; time.sleep(6); text = LOG.read_bytes()[before:].decode("utf-8", "replace") if LOG.exists() else ""
    check(f"{name}: the app starts and stays open", "Rekounts started" in text and p.poll() is None, f"{took:.0f} s, exit {p.poll()}, windows {windows(p.pid)}")
    screenshot(name)
    for line in text.splitlines():
        if " WARNING " in line or " ERROR " in line or "Rekounts started" in line or "downloaded" in line or "Traceback" in line: print("      log:", line[:260])
    return p, text


def stop(p):
    p.kill(); p.wait(30); time.sleep(1)


def speech(*models):
    """The program's own check with a recorded sentence: real time, the real models, all at once."""
    runs = [(m, subprocess.Popen([str(EXE), "--dictation-smoke-test", "--model-dir", str(DATA / "models" / m), "--audio-file", str(FILES / "jfk.flac"), "--report", str(OUT / f"speech-{m}.json")])) for m in models]
    for m, p in runs:
        code = p.wait(240); r = json.loads((OUT / f"speech-{m}.json").read_text()) if (OUT / f"speech-{m}.json").exists() else {}
        check(f"real speech through {m}", code == 0 and r.get("status") == "passed" and r.get("version") == NEW, f"exit {code}, {r.get('engine')}, {r.get('audio_s')} s of speech, text {r.get('total_after_stop_s', 0):.1f} s after stopping")


def program_files(): return {p.relative_to(APP).as_posix(): p for p in APP.rglob("*") if p.is_file() and not p.name.startswith("unins")}


def same_as_zip(allow_more):
    z = zipfile.ZipFile(FILES / f"Rekounts-{NEW}-win64.zip"); want = {i.filename.replace("\\", "/").split("/", 1)[1]: i for i in z.infolist() if not i.filename.replace("\\", "/").endswith("/")}
    have = program_files(); wrong = [n for n, i in want.items() if n not in have or hashlib.sha256(z.read(i)).digest() != hashlib.sha256(have[n].read_bytes()).digest()]; more = sorted(set(have) - set(want))
    check("installed files are the ones in the ZIP", not wrong and (allow_more or not more), f"{len(want)} files, wrong {wrong[:5]}, extra {len(more)}")
    return more


def fresh():
    setup = FILES / "Rekounts-Setup.exe"
    check("nothing of Rekounts on this computer", not installed() and not APP.exists() and not DATA.exists())
    code, took = install(setup); check("installs without questions", code == 0, f"exit {code}, {took}")
    check("Windows lists it once, with its version", [v for v, _ in installed()] == [NEW], installed())
    check("start menu entry", bool(list((Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs").rglob("Rekounts*.lnk"))))
    check("does not start with Windows unless asked", startup_entry() is None)
    same_as_zip(False)
    p, text = start("first-start"); check("fetched the standard model", (DATA / "models/small/model.bin").is_file())
    code, took = install(setup); check("refuses to install over a running app, and leaves it alone", code != 0 and p.poll() is None, f"exit {code}, {took}"); stop(p)
    cfg = DATA / "config.json"; c = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}; c.update(model="cohere-nano", language="en"); cfg.write_text(json.dumps(c), encoding="utf-8")
    p, text = start("with-nano"); check("fetched Nano and uses it", (DATA / "models/cohere-nano/encoder-model.int8.onnx").is_file() and "falling back" not in text and "using installed" not in text); stop(p)
    speech("small", "cohere-nano")
    names = subprocess.run(["ipconfig", "/displaydns"], capture_output=True, text=True, errors="replace").stdout.lower()
    check("never asked for huggingface.co", "huggingface" not in names and "hf.co" not in names, "github.com looked up: " + str("github" in names))
    code = subprocess.run([installed()[0][1], "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=300).returncode; time.sleep(5)
    check("uninstalls cleanly", code == 0 and not EXE.exists() and not installed(), f"exit {code}, program folder left: {APP.exists()}")
    check("uninstalling keeps history and models", (DATA / "history.db").is_file() and (DATA / "models/small/model.bin").is_file())


def upgrade():
    code, took = install(FILES / f"Rekounts-Setup-{OLD}.exe", "/TASKS=startupentry"); check(f"{OLD} installs", code == 0 and [v for v, _ in installed()] == [OLD], took)
    run = startup_entry(); check("start with Windows was chosen", bool(run))
    p, _ = start("old-version"); stop(p)
    cfg = DATA / "config.json"; c = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}; c.update(hotkey="ctrl+alt+f9", language="en", sound_effects=False); cfg.write_text(json.dumps(c), encoding="utf-8")
    texts = ["Call me at 3:30 tomorrow.", "Ñandú, emoji 🎉 and \"quotes\".", "The third one."]
    db = sqlite3.connect(DATA / "history.db")
    for t in texts: db.execute("insert into entries (timestamp, raw_text, cleaned_text, duration_s, word_count) values ('2026-12-01T10:00:00+00:00', ?, ?, 2.5, 4)", (t, t))
    db.execute("insert into dictionary (word, sounds_like, created_at) values ('Kubernetes', 'cooper netties', '2026-12-01T10:00:00+00:00')"); db.commit(); db.close()
    note = json.dumps({"html": "<p>my note</p>", "geometry": [100, 100, 400, 300]}); (DATA / "scratchpad.json").write_text(note, encoding="utf-8")
    model = (DATA / "models/small/model.bin").stat().st_mtime_ns; before = set(program_files())
    code, took = install(FILES / "Rekounts-Setup.exe"); check(f"{NEW} installs over {OLD}", code == 0, f"exit {code}, {took}")
    check("Windows lists only the new version", [v for v, _ in installed()] == [NEW], installed()); check("still starts with Windows", startup_entry() == run)
    left = same_as_zip(True); print(f"      left over from {OLD}: {len(left)} files, {sum((APP / n).stat().st_size for n in left) / 1e6:.1f} MB", sorted({n.split('/')[1] if n.count('/') else n for n in left})[:60])
    p, text = start("after-the-update"); check("does not fetch the model again", "downloaded" not in text and (DATA / "models/small/model.bin").stat().st_mtime_ns == model); stop(p)
    c = json.loads(cfg.read_text(encoding="utf-8")); check("settings are kept", c.get("hotkey") == "ctrl+alt+f9" and c.get("sound_effects") is False and c.get("model", "small") == "small", {k: c.get(k) for k in ("hotkey", "sound_effects", "model")})
    db = sqlite3.connect(DATA / "history.db"); check("history is kept", [r[0] for r in db.execute("select cleaned_text from entries order by id")] == texts); check("dictionary is kept", db.execute("select word, sounds_like from dictionary").fetchall() == [("Kubernetes", "cooper netties")]); db.close()
    check("the note is kept", "my note" in json.loads((DATA / "scratchpad.json").read_text(encoding="utf-8"))["html"])
    c["model"] = "cohere-nano"; cfg.write_text(json.dumps(c), encoding="utf-8"); p, text = start("after-the-update-with-nano"); check("Nano works after the update", (DATA / "models/cohere-nano/encoder-model.int8.onnx").is_file() and "falling back" not in text and "using installed" not in text); stop(p)
    speech("small", "cohere-nano")
    code, took = install(FILES / f"Rekounts-Setup-{OLD}.exe"); check(f"going back to {OLD} installs", code == 0 and [v for v, _ in installed()] == [OLD], f"exit {code}, {took}")
    p, text = start("back-to-the-old-version"); stop(p)
    db = sqlite3.connect(DATA / "history.db"); check("history survives going back", [r[0] for r in db.execute("select cleaned_text from entries order by id")] == texts); db.close()


sums = dict(reversed(l.split()) for l in (FILES / "SHA256SUMS.txt").read_text().splitlines())
for n, h in sums.items(): check(f"checksum of {n}", sha(FILES / n) == h, h[:16])
check("fixed-name files equal the versioned ones", sums["Rekounts-Setup.exe"] == sums[f"Rekounts-Setup-{NEW}.exe"] and sums["Rekounts-windows.zip"] == sums[f"Rekounts-{NEW}-win64.zip"])
try: {"fresh": fresh, "upgrade": upgrade}[sys.argv[1]]()
finally:
    if LOG.exists(): (OUT / "rekounts.log").write_bytes(LOG.read_bytes())
print("\nRESULT:", "everything passed" if not failed else f"{len(failed)} failed: {failed}"); sys.exit(bool(failed))
