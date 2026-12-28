"""Short confirmation of exactly the files that will be published: update with the documented steps, a dictation, a late Cmd+V, the person's own Cmd+V, quitting, the small icon. Throwaway check."""
import struct
import suite, upgrade
from upgrade import *


def small_icon(tag):
    """How colourful are the small pictures of the app's icon? Ours is grey (near 0). Colour noise means that macOS reads them wrongly."""
    img = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(APP); raw = Path(f"{APP}/Contents/Resources/icon.icns"); data = raw.read_bytes() if raw.exists() else b""; at, kinds = 8, []
    while at + 8 <= len(data): kinds.append(data[at:at + 4].decode("latin1")); at += struct.unpack(">I", data[at + 4:at + 8])[0]
    out = {}
    for px in (16, 32, 64):
        rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(None, px, px, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
        AppKit.NSGraphicsContext.saveGraphicsState(); AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)); img.drawInRect_(AppKit.NSMakeRect(0, 0, px, px)); AppKit.NSGraphicsContext.restoreGraphicsState()
        c = [rep.colorAtX_y_(x, y) for x in range(px) for y in range(px)]; out[px] = round(sum(max(k.redComponent(), k.greenComponent(), k.blueComponent()) - min(k.redComponent(), k.greenComponent(), k.blueComponent()) for k in c) / len(c), 3)
        rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(OUT / f"icon-{tag}-{px}.png"), True)
    say(f"icon of the {tag} app: pictures in the file {kinds} | colour at 16, 32, 64 pixels: {out}"); return out


def old_icon(): small_icon("old")


def new_icon():
    """The list where a person has to find Rekounts."""
    out = small_icon("new"); check("the small icon is clean", all(v < 0.1 for v in out.values()), out); pane("Accessibility"); time.sleep(1); shot("accessibility-list"); sh("killall 'System Settings'", show=False)


def before_waiting():
    """How the old version did it. Only noted: this is the picture from before, not a failure of the new one."""
    n = len(results); suite.two_waiting("old"); say("BEFORE, on", OLD_ONE, "->", [(("ok" if ok else "FAIL"), what, detail[:200]) for ok, what, detail in results[n:]]); del results[n:]


def after_waiting(): suite.two_waiting("new")
def late(): suite.held_back((0.9,))
def own(): suite.own_paste(((0.5, 0.06),))


if __name__ == "__main__": run((machine, microphone, prepare, old_version, old_icon, before_waiting, update, new_icon, late, own, suite.own_menu, after_waiting, suite.quit_at_once))
