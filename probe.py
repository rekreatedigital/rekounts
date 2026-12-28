"""Set-up only, no Rekounts: a second microphone, a new default, an unplugged one."""
import ctypes, sound, subprocess, sys, time
import numpy as np, sounddevice as sd
def say(t): print(t, flush=True)
def show(what):
    say(f"\n=== {what}"); [say("   " + " | ".join(map(str, e))) for e in sound.endpoints()]; say(sound.programs_see()); m = ctypes.WinDLL("winmm"); say(f"this running program counts {m.waveInGetNumDevs()} microphones")
def hear(play_on, listen_to):
    """Fresh program: a tone on one device, listened to on another. Level 0 = silence."""
    code = f"import numpy as np, sounddevice as s; t=np.arange(48000*2)/48000; s.default.device=({listen_to!r},{play_on!r}); a=s.playrec((.4*np.sin(2*np.pi*440*t)).astype('float32'),samplerate=48000,channels=1,blocking=True); print(round(float(np.sqrt((a[24000:]**2).mean())),3))"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True); return (r.stdout or r.stderr[-160:]).strip().replace("\n", " ")
show("one sound card"); first = [e for e in sound.endpoints() if e[1] == 1]
say("\na second one: " + sound.second_card()); time.sleep(5); show("two sound cards")
new = [e for e in sound.endpoints() if e[1] == 1 and e[3] not in [f[3] for f in first]]; say(f"new: {[(e[0], e[4]) for e in new]}")
mic2 = next((e for e in new if e[0] == "in"), None); out2 = next((e for e in new if e[0] == "out" and "16" not in e[4]), None); mic1 = next(e for e in first if e[0] == "in"); out1 = next(e for e in first if e[0] == "out" and e[2])
if mic2 and out2:
    say("make it the default: " + sound.make_default(mic2[3]) + " " + sound.make_default(out2[3])); time.sleep(2); show("the second one is the default")
    names = [d["name"] for d in sd.query_devices()]
    for o in (out1, out2):
        for m in (mic1, mic2): say(f"   played on {o[4]!r}, heard on {m[4]!r}: " + hear(o[4] + ", Windows DirectSound", m[4] + ", Windows DirectSound"))
for e in filter(None, (mic2, mic1)): say(f"\nunplug {e[4]}: " + sound.unplug(e[3])); time.sleep(1.5)
show("no microphone, the sound cards stay")
r = subprocess.run([sys.executable, "-c", "import sounddevice as s; s.InputStream(samplerate=16000, channels=1)"], capture_output=True, text=True); say("a program that opens the default microphone now gets: " + (r.stderr.strip().splitlines() or ["no error"])[-1])
say("\nplug in again: " + sound.plug_in(mic1[3])); time.sleep(1.5); show("plugged in again")
