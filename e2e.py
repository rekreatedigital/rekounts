"""The released Mac app on a real Mac: the published update steps, a simpler way, and what a new user sees.

Throwaway check for one release.
"""
import os, struct, uuid

from mac import *
from update import *

END = T0 + 5.6 * 60


def chunks(data):
    i, out = 8, []
    while i < len(data): n = struct.unpack(">I", data[i + 4:i + 8])[0]; out.append((data[i:i + 4], data[i + 8:i + n])); i += n
    return out


def icon():
    """Why is the small icon coloured noise? Ours, ours without the two smallest pictures, and one made by Apple's own tool."""
    install(NEW, "new"); src = Path(APP) / "Contents/Resources" / plistlib.loads((Path(APP) / "Contents/Info.plist").read_bytes())["CFBundleIconFile"]
    ours = src.read_bytes(); work = Path("/tmp/e2e-icons"); (work / "a.iconset").mkdir(parents=True)
    names = {b"icp4": "16x16", b"ic11": "16x16@2x", b"icp5": "32x32", b"ic12": "32x32@2x", b"ic07": "128x128", b"ic13": "128x128@2x", b"ic08": "256x256", b"ic14": "256x256@2x", b"ic09": "512x512", b"ic10": "512x512@2x"}
    for t, p in chunks(ours): (work / "a.iconset" / f"icon_{names[t]}.png").write_bytes(p)
    sh(["iconutil", "-c", "icns", str(work / "a.iconset"), "-o", str(work / "apple.icns")])
    apple = (work / "apple.icns").read_bytes(); say("ours:", [(t.decode(), len(p), p[:4]) for t, p in chunks(ours)]); say("Apple's tool, from the same pictures:", [(t.decode(), len(p), p[:4]) for t, p in chunks(apple)])
    keep = b"".join(t + struct.pack(">I", len(p) + 8) + p for t, p in chunks(ours) if t not in (b"icp4", b"icp5"))
    for name, data in (("ours", ours), ("without-icp4-icp5", b"icns" + struct.pack(">I", len(keep) + 8) + keep), ("apple", apple)):
        c = work / f"{name}.app/Contents"; (c / "MacOS").mkdir(parents=True); (c / "Resources").mkdir(); (c / "Resources/icon.icns").write_bytes(data)
        (c / "MacOS/run").write_text("#!/bin/sh\n"); os.chmod(c / "MacOS/run", 0o755); (OUT / f"{name}.icns").write_bytes(data)
        (c / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier=f"test.icon.{name}", CFBundleExecutable="run", CFBundleIconFile="icon.icns", CFBundlePackageType="APPL", CFBundleName=name)))
        img = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(str(c.parent))
        for px in (16, 32, 64):
            rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(None, px, px, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
            g = AppKit.NSGraphicsContext; g.saveGraphicsState(); g.setCurrentContext_(g.graphicsContextWithBitmapImageRep_(rep))
            img.drawInRect_fromRect_operation_fraction_(AppKit.NSMakeRect(0, 0, px, px), AppKit.NSZeroRect, AppKit.NSCompositingOperationCopy, 1.0); g.restoreGraphicsState()
            rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(OUT / f"icon-{name}-{px}.png"), True)


def after_an_update():
    """macOS remembers the old version, exactly as measured in the run before."""
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); grant(BID, THREE, stale)


def published_steps():
    global stale
    install(OLD, "old"); stale = requirement()[1]; install(NEW, "new"); sh(["shasum", "-a", "256", str(NEW)]); after_an_update(); launch(); shot("A-after-the-update"); say("Rekounts says:", state())
    for which in ("Accessibility", "Input Monitoring"): minus(which, "A"); plus(which, "A")
    switch("Microphone", False, "A"); switch("Microphone", True, "A"); quit_app(); launch(); all_allowed("published steps: everything counts afterwards"); question("A-after")
    dictate("A-published-steps", **SHORT)
    if question("A-while-dictating"):
        say("answered:", button("UserNotificationCenter", ("Allow",))); time.sleep(1.5); say("macOS remembers:", {n: remembered(n) for n in PANES}); dictate("A-second-try", **SHORT)


def simpler_steps():
    """Quit Rekounts, take it out of both lists, open it, allow everything as on the first day."""
    after_an_update()
    for which in ("Accessibility", "Input Monitoring"): minus(which, "B")
    launch(); question("B-first-start"); by_hand("B"); quit_app(); launch(); all_allowed("simpler steps: everything counts afterwards"); dictate("B-whole-clip-small-model")


def nano():
    quit_app(); set_config(model="cohere-nano", language="en"); launch(); dictate("nano-model"); dictate("nano-hands-free", hands_free=True)


def downloaded_with_a_browser():
    """What a new user meets first: the file carries the browser's mark 'from the internet'."""
    quit_app(); sh(["tccutil", "reset", "All", BID]); install(NEW, "browser")
    sh(f"xattr -r -w com.apple.quarantine '0083;{int(time.time()):x};Safari;{uuid.uuid4()}' {APP}"); sh(f"spctl -a -vvv {APP}; codesign --verify --deep --strict -v {APP}")
    sh(["open", "-a", APP]); time.sleep(6); shot("browser-first-open"); say("macOS says:", dump("CoreServicesUIAgent", "gatekeeper")); say("pressed", button("CoreServicesUIAgent", ("Done", "OK", "Cancel")))
    sh(["open", "x-apple.systempreferences:com.apple.preference.security?Security"]); time.sleep(4); t = dump("System Settings", "open-anyway"); shot("open-anyway"); say([x for x in t if "Rekounts" in str(x) or "Anyway" in str(x)])
    say("pressed", button("System Settings", ("Open Anyway",))); time.sleep(3); shot("open-anyway-2"); say("macOS says:", dump("CoreServicesUIAgent", "gatekeeper-2")); say("pressed", button("CoreServicesUIAgent", ("Open Anyway", "Open")))
    time.sleep(3); shot("open-anyway-3"); say("SecurityAgent shows:", dump("SecurityAgent", "gatekeeper-3") if pid_of("SecurityAgent") else None)


if __name__ == "__main__":
    for s in (machine, microphone, prepare, icon, published_steps, simpler_steps, nano, downloaded_with_a_browser):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    finish()
