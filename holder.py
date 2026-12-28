"""Another program that uses the clipboard, a little slowly, as clipboard managers and remote desktops do. It never changes anything on it.
usage: holder.py after <wait> <hold>    open it once, <wait> seconds after the next change
       holder.py before <hold> <free>   open it again and again until something changes"""
import ctypes, os, sys, time
if os.environ.get("GITHUB_ACTIONS") != "true": sys.exit("Only for throwaway computers: this blocks the clipboard.")
u = ctypes.WinDLL("user32"); first, second = map(float, sys.argv[2:4]); seen, end = u.GetClipboardSequenceNumber(), time.time() + 60; times = 0
def changed(): return u.GetClipboardSequenceNumber() != seen
def have(seconds):
    if not u.OpenClipboard(None): return 0
    time.sleep(seconds); u.CloseClipboard(); return 1
if sys.argv[1] == "after":
    while not changed() and time.time() < end: time.sleep(.001)
    time.sleep(first); times = have(second)
else:
    while not changed() and time.time() < end: times += have(first); time.sleep(second)
print(f"           (the other program had the clipboard {times} times)", flush=True)
