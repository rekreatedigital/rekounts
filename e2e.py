"""Does a whole dictation work on a real Mac with the BUILT app? Throwaway check for one release.

microphone -> hold Control+Command -> speak -> release -> the words arrive in TextEdit
"""
from mac import *

NEW, OLD = next(Path("new").glob("*.dmg")).resolve(), next(Path("old").glob("*.dmg")).resolve()
END = T0 + 11 * 60          # leave time to upload the evidence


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

finish()
