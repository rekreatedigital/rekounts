"""A keyboard for macOS that exists only in software, but arrives through the same driver as one on a cable. Needs root. Reads lines "modifiers key" (USB codes), answers "sent"."""
import ctypes, sys, time
import Foundation, objc

iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
PLAN = bytes.fromhex("05010906a101050719e029e71500250175019508810295017508810195057501050819012905910295017503910195067508150025650507190029658100c0")          # the plain keyboard every computer knows
props = Foundation.NSDictionary.dictionaryWithDictionary_({"ReportDescriptor": Foundation.NSData.dataWithBytes_length_(PLAN, len(PLAN)), "VendorID": 0x05AC, "ProductID": 0x0250, "Product": "Test keyboard", "Transport": "USB", "CountryCode": 33, "PrimaryUsagePage": 1, "PrimaryUsage": 6})
make = iokit.IOHIDUserDeviceCreateWithProperties; make.restype = ctypes.c_void_p; make.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
send = iokit.IOHIDUserDeviceHandleReportWithTimeStamp; send.restype = ctypes.c_int32; send.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_long]
clock = ctypes.CDLL(None).mach_absolute_time; clock.restype = ctypes.c_uint64
board = make(None, objc.pyobjc_id(props), 0)
print("ready" if board else "refused", flush=True)
for line in sys.stdin if board else ():
    mods, code = (int(x, 0) for x in line.split()); r = send(board, clock(), bytes([mods, 0, code, 0, 0, 0, 0, 0]), 8); print(f"sent {r:#x}", flush=True)
