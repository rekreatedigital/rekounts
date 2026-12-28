"""Stands for a text program that reacts late: holds back the next Cmd+V of one program for some seconds, then lets it through."""
import sys, time
import Quartz as Q

wait, pid = float(sys.argv[1]), int(sys.argv[2]); held = []


def seen(proxy, kind, e, _):
    if Q.CGEventGetIntegerValueField(e, Q.kCGKeyboardEventKeycode) == 9 and Q.CGEventGetIntegerValueField(e, Q.kCGEventSourceUnixProcessID) == pid and len(held) < 2:
        held.append((time.perf_counter(), Q.CGEventCreateCopy(e)))
        if len(held) == 2: Q.CFRunLoopStop(Q.CFRunLoopGetCurrent())
        return None
    return e


tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionDefault, Q.CGEventMaskBit(Q.kCGEventKeyDown) | Q.CGEventMaskBit(Q.kCGEventKeyUp), seen, None)
print("ready" if tap is not None else "no tap", flush=True)
Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), Q.CFMachPortCreateRunLoopSource(None, tap, 0), Q.kCFRunLoopCommonModes); Q.CGEventTapEnable(tap, True); Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 100, False)
Q.CGEventTapEnable(tap, False)
if held:
    time.sleep(max(0, wait - (time.perf_counter() - held[0][0])))
    for _, e in held: Q.CGEventPost(Q.kCGSessionEventTap, e)
    print(f"Cmd+V came through {time.perf_counter() - held[0][0]:.2f} s late", flush=True); time.sleep(0.3)
else: print("no Cmd+V seen", flush=True)
