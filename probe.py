"""Set-up only, no Rekounts: a second microphone from another maker's driver, a new default, one unplugged and plugged in again."""
import ctypes, subprocess, time
from pathlib import Path
from PIL import ImageGrab
import sound
Path("out").mkdir(exist_ok=True); m = ctypes.WinDLL("winmm"); T0 = time.time()
class Caps(ctypes.Structure): _fields_ = [("a", ctypes.c_ushort), ("b", ctypes.c_ushort), ("c", ctypes.c_uint), ("name", ctypes.c_wchar * 32), ("d", ctypes.c_uint), ("e", ctypes.c_ushort), ("f", ctypes.c_ushort)]
m.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(Caps), ctypes.c_uint]; m.waveInMessage.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t]
def say(t): print(f"[{time.time() - T0:5.1f}] {t}", flush=True)
def running_program():
    """What this program, already running, hears from Windows: names, and which one is the default."""
    names = []
    for i in range(m.waveInGetNumDevs()): c = Caps(); m.waveInGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)); names.append(c.name)
    d, s = ctypes.c_uint(99), ctypes.c_uint(); m.waveInMessage(ctypes.c_void_p(-1), 0x2015, ctypes.addressof(d), ctypes.addressof(s)); return names, d.value
def show(what):
    say(f"=== {what}"); [print("   " + " | ".join(map(str, e))) for e in sound.endpoints() if e[0] == "in"]; say(f"a running program sees {running_program()}")
mics = lambda: {e[3]: e for e in sound.endpoints() if e[0] == "in" and e[1] == 1}
show("one sound card"); cable = next(iter(mics().values())); exe = next(Path("second").rglob("*.exe")).resolve()
say(sound.ps(f"$s=Get-AuthenticodeSignature '{exe}'; \"$($s.Status) $($s.SignerCertificate.Subject)\"; if ($s.Status -eq 'Valid') {{ $s.SignerCertificate | Export-Certificate -FilePath maker.cer | Out-Null; Import-Certificate maker.cer -CertStoreLocation Cert:\\LocalMachine\\TrustedPublisher | Out-Null }}"))
t = time.time()
try: say(f"its set-up ended with {subprocess.run([str(exe), '-i', '-h'], timeout=75).returncode} after {time.time() - t:.0f} s")
except subprocess.TimeoutExpired: say("its set-up still runs after 75 s")
ImageGrab.grab().save("out/setup.png"); time.sleep(4); show("after the second set-up"); new = [e for i, e in mics().items() if i != cable[3]]; say(f"new microphones: {[e[4] for e in new]}")
if new:
    say(f"make {new[0][4]} the default: " + sound.make_default(new[0][3])); show("the new one is the default"); say("back: " + sound.make_default(cable[3])); show("the old one is the default again")
t = time.time(); say("unplug the cable: " + sound.unplug(cable[3])); say(f"   took {time.time() - t:.1f} s"); show("cable unplugged"); t = time.time(); say("plug it in again: " + sound.plug_in(cable[3])); say(f"   took {time.time() - t:.1f} s"); show("cable plugged in again")
if new: say("make the cable the default: " + sound.make_default(cable[3])); show("at the end"); print(sound.programs_see())
