"""A small text program that is busy when Cmd+V comes: it reads the clipboard only some tenths of a second later, like a slow web page."""
import sys, time
from pathlib import Path
import AppKit, objc

late, out = float(sys.argv[1]), Path(sys.argv[2]); out.write_text(""); note = out.with_suffix(".read.txt"); note.write_text("")


class Page(AppKit.NSTextView):
    def performKeyEquivalent_(self, e):
        if e.keyCode() != 9 or not e.modifierFlags() & AppKit.NSEventModifierFlagCommand: return objc.super(Page, self).performKeyEquivalent_(e)
        time.sleep(late); self.pasteAsPlainText_(None); out.write_text(str(self.string())); note.write_text(note.read_text() + f"{time.time():.2f} "); return True


app = AppKit.NSApplication.sharedApplication(); app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
box = AppKit.NSMakeRect(200, 300, 700, 300); win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(box, AppKit.NSWindowStyleMaskTitled, AppKit.NSBackingStoreBuffered, False)
page = Page.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 700, 300)); win.setTitle_(f"Reads the clipboard {late} s late"); win.setContentView_(page); win.makeKeyAndOrderFront_(None); win.makeFirstResponder_(page)
app.activateIgnoringOtherApps_(True); app.run()
