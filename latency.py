"""How long after Cmd+V does TextEdit really read the clipboard? The text is only promised; macOS tells us when somebody asks for it."""
import sys, time
import AppKit, Quartz, objc

ASKED = []


class Promise(AppKit.NSObject, protocols=[objc.protocolNamed("NSPasteboardItemDataProvider")]):
    def pasteboard_item_provideDataForType_(self, board, item, kind):
        ASKED.append(time.perf_counter()); item.setString_forType_("x ", kind)


board, promise, took = AppKit.NSPasteboard.generalPasteboard(), Promise.alloc().init(), []
for n in range(int(sys.argv[1])):
    if n == 3 and not any(took): break          # the promise does not work here, do not waste time
    ASKED.clear(); item = AppKit.NSPasteboardItem.alloc().init(); item.setDataProvider_forTypes_(promise, ["public.utf8-plain-text"]); board.clearContents(); board.writeObjects_([item])
    for down in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, 9, down); Quartz.CGEventSetFlags(e, Quartz.kCGEventFlagMaskCommand); Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
    t = time.perf_counter()
    while not ASKED and time.perf_counter() - t < 4: AppKit.NSRunLoop.currentRunLoop().runMode_beforeDate_(AppKit.NSDefaultRunLoopMode, AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.01))
    took.append(round((ASKED[0] - t) * 1000) if ASKED else None); time.sleep(0.25)
good = sorted(x for x in took if x is not None); print("milliseconds until the text was read:", took)
if good: print(f"middle {good[len(good) // 2]} ms, slowest {good[-1]} ms, later than 200 ms: {sum(x > 200 for x in good)} of {len(took)}, never read: {took.count(None)}")
