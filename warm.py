"""0.5.0 once more: a lost key release when the microphone was used a moment before, so that it opens quickly. Throwaway check."""
import lost, lost2
from lost2 import *
from final import look_at

END = T0 + 6.5 * 60


def warm(name, stuck=CTRL, tries=4):
    fresh(name)
    for _ in range(2): hotkey_down(); time.sleep(0.9); hotkey_up(); time.sleep(3.5)
    at = log_size(); tap(); time.sleep(0.12); tap(); time.sleep(1.2); double = doing(at); say("for comparison, a deliberate double tap of the whole hotkey gives:", double); tap(); time.sleep(4); trace(log_from(at)); say("and after one more tap:", doing(at))
    happened = []
    for n in range(tries):
        before, at = entries(), log_size(); swallowed_release(stuck); time.sleep(0.6); p = subprocess.Popen(["afplay", str(CLIP)]); time.sleep(0.4); two_quick_ones(stuck); time.sleep(1.2); now = doing(at); happened.append(now); say(f"try {n + 1}: after two ordinary shortcuts Rekounts is", now)
        if now != "IDLE":
            shot(f"{name}-recording-by-itself"); p.wait(); time.sleep(0.5); say("the speech is over:", doing(at)); shortcut(KEY_V) if stuck == CTRL else lone(CTRL); t = time.time()
            while time.time() - t < 40 and entries() == before: time.sleep(0.3)
            time.sleep(2); shot(f"{name}-after"); trace(log_from(at)); say("the letter now:", repr(textedit_text())); say("new in History:", entries()[len(before):]); break
        p.kill(); trace(log_from(at)); time.sleep(1.5)
    check(f"{name}: a double tap can be recognised on this machine at all", double == "HANDS_FREE", double); check(f"{name}: Rekounts does not record by itself", all(h == "IDLE" for h in happened), happened)


def warm_control(): warm("warm-control", CTRL)
def warm_command(): warm("warm-command", CMD)


if __name__ == "__main__":
    for s in (machine, microphone, prepare, ready, warm_control, warm_command):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    (OUT / "gestures.log").write_text("\n".join(x for x in LOG.read_text("utf-8", "replace").splitlines() if "gesture" in x or "combo" in x or "hotkey" in x)); finish()
