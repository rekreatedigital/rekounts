"""Acceptance of the 0.5.3 Mac preview: a small screen, the update from 0.5.0, Nano, lost key releases. Throwaway check."""
import final, lost, lost2
from final import *

END = T0 + 8.5 * 60


def set_screen(w, h):
    d = Quartz.CGMainDisplayID(); m = next((m for m in Quartz.CGDisplayCopyAllDisplayModes(d, None) or [] if (Quartz.CGDisplayModeGetWidth(m), Quartz.CGDisplayModeGetHeight(m)) == (w, h)), None)
    say(f"screen {w}x{h}:", "not possible here" if m is None else Quartz.CGDisplaySetDisplayMode(d, m, None)); time.sleep(3); return Quartz.CGDisplayPixelsWide(d), Quartz.CGDisplayPixelsHigh(d)


def small_screen():
    """The first start on screens like those of a MacBook: can macOS's question be seen and answered next to our window?"""
    size = set_screen(1280, 960); install(NEW, "new"); sh(["shasum", "-a", "256", str(NEW)]); launch(); shot("0-first-start-small-screen"); (seen, b, text), _ = question_at_start("small screen")
    check(f"0. on a screen of {size}: macOS's question can be answered at the first start", b, text)
    for w, h in ((1344, 1008), (1024, 768)):          # wider than that is easy, smaller than that does not exist in a MacBook
        quit_app(); sh("killall universalAccessAuthWarn", show=False); sh(["tccutil", "reset", "All", BID], show=False); size = set_screen(w, h); launch(); shot(f"0-first-start-{w}"); (seen, b, text), _ = question_at_start(f"{w}"); say(f"on a screen of {size}: macOS's question is", text)
    set_screen(1920, 1080)


def nano(): quit_app(); set_config(model="cohere-nano", language="en"); launch(); dictate("4-nano")
def small_model_again(): quit_app(); set_config(model=MODEL.get("model", "small"), language=MODEL.get("language", "auto"))


def remember_model(): MODEL.update({k: v for k, v in json.loads((DATA / "config.json").read_text()).items() if k in ("model", "language")}); say("the model before:", MODEL)


MODEL = {}
if __name__ == "__main__":
    for s in (machine, microphone, prepare, small_screen, update_from_050, remember_model, nano, small_model_again, d_control_fixed, d_command_fixed):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
