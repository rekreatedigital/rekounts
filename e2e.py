"""Does a whole dictation work on a real Mac with the BUILT app? Throwaway check for one release.

microphone -> hold Control+Command -> speak -> release -> the words arrive in TextEdit
"""
import json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

from mac import *
import mac

NEW, OLD = next(Path("new").glob("*.dmg")).resolve(), next(Path("old").glob("*.dmg")).resolve()
CLIP = Path("jfk.flac").resolve()
END = T0 + 11 * 60          # leave time to upload the evidence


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


def dictate(name, wait=150, clip=CLIP, expect=("ask", "country", "fellow", "americans")):
    doc = OUT / f"{name}.txt"; doc.write_text("")
    sh(["open", "-a", "TextEdit", str(doc)]); time.sleep(3)
    say("in front:", front(), "| the document says:", repr(textedit_text()))
    fill_clipboard(f"my own clipboard, before {name}"); before = clipboard()
    at = log_size(); hotkey_down(); t = time.time(); time.sleep(1.0)
    say("keys held (control, command):", held())
    p = subprocess.Popen(["afplay", str(clip)]); time.sleep(5); shot(f"{name}-speaking"); say("still held:", held()); p.wait(); time.sleep(0.4)
    say(f"releasing after {time.time() - t:.1f} s; held until now:", held()); hotkey_up(); t = time.time(); text = ""
    while time.time() - t < wait:
        text = textedit_text() or ""
        if text.strip(): break
        if any(s in log_from(at) for s in ("No speech", "Transcription failed", "Microphone error", "dictation timing")) and time.time() - t > 3: time.sleep(1.5); text = textedit_text() or ""; break
        time.sleep(0.2)
    took = time.time() - t; time.sleep(1.5); shot(f"{name}-after")
    show_log(log_from(at)); say("TextEdit now says:", repr(text)); (OUT / f"{name}-arrived.txt").write_text(text or "")
    w = words(text); after = clipboard()
    check(f"{name}: the spoken words arrive in TextEdit", all(x in w for x in expect), f"{took:.1f} s after release: {text!r}")
    check(f"{name}: the clipboard is what it was before", before == after and before, f"{before} -> {after}")
    say("keys after release:", held(), "pbpaste:", sh(["pbpaste"], show=False)[1][:80])
    return text


def history():
    db = DATA / "history.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            n = c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]; say("history table", t, n)
        return True


def first_start():
    v, req = install(NEW, "new")
    launch(); shot("first-start-no-permissions")
    for who in ("Rekounts", "UserNotificationCenter", "universalAccessAuthWarn"): say(who, "shows:", dump(who, f"first-{who}"))


def goal1():
    quit_app(); _, h = requirement(); grant(BID, THREE, h); grants("granted:")
    launch(); say("Rekounts shows:", dump("Rekounts", "granted")); shot("granted")
    dictate("small-model")


def goal3():
    quit_app(); set_config(model="cohere-nano", language="en")
    launch(); say("Rekounts shows:", dump("Rekounts", "nano"))
    dictate("nano-model")
    sh(f"ls '{DATA}/models'"); history()


def settings_pane(anchor, tag):
    sh(["open", f"x-apple.systempreferences:com.apple.preference.security?{anchor}"], show=False); time.sleep(5)
    t = dump("System Settings", tag); shot(tag); say(tag, "shows:", t[:60])


def goal4():
    quit_app(); set_config(model="small", sound_volume=0.05); history()
    install(OLD, "old"); _, h = requirement(); grant(BID, THREE, h); grants("old app, allowed:")
    launch(); say("old Rekounts shows:", dump("Rekounts", "old")); shot("old-version")
    dictate("old-version")
    quit_app(); install(NEW, "new-over-old"); grants("after replacing:")
    launch(); say("updated Rekounts shows:", dump("Rekounts", "updated")); shot("updated")
    for who in ("UserNotificationCenter", "universalAccessAuthWarn"): say(who, "shows:", dump(who, f"updated-{who}"))
    grants("after first start of the new one:")
    c = json.loads((DATA / "config.json").read_text()); check("update: settings survive", c.get("sound_volume") == 0.05, c.get("sound_volume")); history()
    for anchor, tag in (("Privacy_Accessibility", "settings-accessibility"), ("Privacy_ListenEvent", "settings-input-monitoring"), ("Privacy_Microphone", "settings-microphone")):
        settings_pane(anchor, tag)


for s in (machine, microphone, first_start, goal1, goal3, goal4):
    if time.time() < END: step(s)
    else: results.append((False, f"{s.__name__} not reached in time", ""))

print("\n===== leftovers")
sh("ls -la ~/Library/Logs/DiagnosticReports/ /Library/Logs/DiagnosticReports/ | grep -i rekounts")
for p in list((Path.home() / "Library/Logs/DiagnosticReports").glob("Rekounts*"))[:3]: shutil.copy(p, OUT / p.name)
for n in ("rekounts.log", "rekounts-crash.log"):
    if (DATA / "logs" / n).exists(): shutil.copy(DATA / "logs" / n, OUT / n)
if (DATA / "config.json").exists(): shutil.copy(DATA / "config.json", OUT / "config.json")
sh("sudo pkill -f 'log stream'", show=False)
print("\n===== SUMMARY")
for ok, what, detail in results: print(("ok    " if ok else "FAIL  ") + what + (f"  [{detail[:400]}]" if detail else ""))
