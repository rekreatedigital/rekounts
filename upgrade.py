"""Plain update from the Mac preview people have now, the way docs/macos-preview.md says it. Settings and History must survive. Throwaway check."""
import plistlib
from final import *

END = T0 + float(sys.argv[2]) * 60; OLD_ONE = []


def version(): return plistlib.loads(Path(f"{APP}/Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]


def old_version():
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID]); install(OLD, "old"); OLD_ONE.append(version()); grant(BID, THREE, requirement()[1]); launch(); all_allowed(f"{OLD_ONE[0]} is installed and allowed"); dictate("before-the-update", **SHORT)


def update():
    """Quit, replace the app, remove the two old entries with the minus button, open, Allow... for all three, quit and reopen."""
    quit_app(); set_config(sound_volume=0.05); before = entries(); install(NEW, "new"); new = version(); sh("shasum -a 256 new/*.dmg"); sh("killall 'System Settings'", show=False); time.sleep(1); ASKED.clear()
    for which in ("Accessibility", "Input Monitoring"): minus(which, "update")
    launch(); shot("opened-after-the-update"); (seen, b, text), _ = question_at_start("after the update"); say("macOS's question about Input Monitoring at this start:", text); say("Rekounts says:", state())
    allow_everything("update"); dictate_or_follow_the_guide("after-the-update")
    c = json.loads((DATA / "config.json").read_text()); check(f"update {OLD_ONE[0]} -> {new}: settings kept", c.get("sound_volume") == 0.05, c.get("sound_volume")); now = entries()
    check(f"update {OLD_ONE[0]} -> {new}: History kept", before and now[:len(before)] == before, f"{len(before)} before, {len(now)} now"); say("password asked:", len(ASKED), "time(s)")


def run(steps):
    for s in steps:
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    finish()


if __name__ == "__main__":
    subprocess.Popen([sys.executable, "observer.py", str(OUT / "events.log")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); run((old_version, update))
