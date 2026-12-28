"""Stands for any program that swallows one key release: drops the next release of one modifier key, then leaves."""
import sys
import Quartz as Q

code, mask = int(sys.argv[1]), int(sys.argv[2], 16)


def seen(proxy, kind, e, _):
    if kind == Q.kCGEventFlagsChanged and Q.CGEventGetIntegerValueField(e, Q.kCGKeyboardEventKeycode) == code and not Q.CGEventGetFlags(e) & mask:
        print("swallowed one release", flush=True); Q.CFRunLoopStop(Q.CFRunLoopGetCurrent()); return None
    return e


tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionDefault, 1 << Q.kCGEventFlagsChanged, seen, None)
print("ready" if tap is not None else "no tap", flush=True)
Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), Q.CFMachPortCreateRunLoopSource(None, tap, 0), Q.kCFRunLoopCommonModes)
Q.CGEventTapEnable(tap, True); Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 20, False)
