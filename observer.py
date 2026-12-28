"""Writes down every key press and click the Mac sees, and which program made it."""
import sys, time
import Quartz as Q

NAMES = {1: "mouse down", 2: "mouse up", 10: "key down", 11: "key up", 12: "modifiers"}
f = open(sys.argv[1], "w", buffering=1)


def seen(proxy, kind, e, _):
    f.write(f"{time.strftime('%T')} {NAMES.get(kind, kind)} key={Q.CGEventGetIntegerValueField(e, Q.kCGKeyboardEventKeycode)} "
            f"flags={Q.CGEventGetFlags(e):#x} from_pid={Q.CGEventGetIntegerValueField(e, Q.kCGEventSourceUnixProcessID)}\n")
    return e


tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGTailAppendEventTap, Q.kCGEventTapOptionListenOnly, sum(1 << k for k in NAMES), seen, None)
f.write(f"watching: {tap is not None}\n")
Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), Q.CFMachPortCreateRunLoopSource(None, tap, 0), Q.kCFRunLoopCommonModes)
Q.CGEventTapEnable(tap, True); Q.CFRunLoopRun()
