"""Does a whole dictation work on a real Mac with the BUILT app? Throwaway check for one release.

microphone -> hold Control+Command -> speak -> release -> the words arrive in TextEdit
"""
from mac import *
from update import *


def allowed_or_forced(what):
    """By hand if this macOS lets a test do that; otherwise write the same thing where macOS keeps it."""
    if not all_allowed(what):
        quit_app(); grant(BID, THREE, requirement()[1]); launch(); all_allowed("(written into macOS's own list instead)")


def new_version_allowed_by_hand():
    install(NEW, "new"); sh(["tccutil", "reset", "All", BID]); launch(); shot("first-start"); question("first-start")
    by_hand("new"); quit_app(); launch(); allowed_or_forced("0.5.0: allowed by hand, everything counts after reopening"); shot("reopened")
    dictate("small-model")


def nano():
    quit_app(); set_config(model="cohere-nano", language="en", sound_volume=0.05); launch()
    dictate("nano-model"); dictate("nano-33-seconds", times=3); dictate("nano-hands-free", hands_free=True); history()


def update_from_the_old_preview():
    quit_app(); set_config(model="small"); install(OLD, "old"); sh(["tccutil", "reset", "All", BID]); launch(); by_hand("old"); quit_app(); launch()
    allowed_or_forced("old version: allowed by hand, everything counts after reopening"); dictate("old-version", **SHORT)
    quit_app(); install(NEW, "new-over-old"); launch(); shot("updated"); question("updated"); say("after the update Rekounts says:", state())
    for which in PANES: pane(which); say("System Settings,", which, "-> Rekounts is shown as on:", is_on(row()[1])); shot(f"updated-settings-{which}")
    grants("after the update:"); c = json.loads((DATA / "config.json").read_text()); check("update: settings survive", c.get("sound_volume") == 0.05, c.get("sound_volume")); history()


if __name__ == "__main__":
    for s in (machine, microphone, prepare, new_version_allowed_by_hand, nano, update_from_the_old_preview, way_1_off_and_on):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    finish()
