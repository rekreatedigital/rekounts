"""Microphones for the test: which are there, which is the default, plug in, unplug. Only for throwaway computers."""
import os, re, subprocess, sys, time
from pathlib import Path
if os.environ.get("GITHUB_ACTIONS") != "true": sys.exit("Only for throwaway computers: this changes the sound devices.")

# Windows' own calls behind its sound settings: SetDefaultEndpoint, and SetEndpointVisibility ("Disable" / "Enable")
SHARP = r'''
using System; using System.Runtime.InteropServices; using System.Collections.Generic;
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class Enumerator {}
[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IDevices { [PreserveSig] int EnumAudioEndpoints(int flow, int mask, out ICollection c); [PreserveSig] int GetDefaultAudioEndpoint(int flow, int role, out IDevice d); }
[ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface ICollection { [PreserveSig] int GetCount(out uint n); [PreserveSig] int Item(uint i, out IDevice d); }
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IDevice { [PreserveSig] int Activate(ref Guid id, int ctx, IntPtr p, out IntPtr o); [PreserveSig] int OpenPropertyStore(int access, out IStore s); [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id); [PreserveSig] int GetState(out int state); }
[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IStore { [PreserveSig] int GetCount(out uint n); [PreserveSig] int GetAt(uint i, out Key k); [PreserveSig] int GetValue(ref Key k, out Variant v); }
[StructLayout(LayoutKind.Sequential, Pack = 4)] struct Key { public Guid fmt; public int pid; }
[StructLayout(LayoutKind.Sequential)] struct Variant { public ushort vt; public ushort a, b, c; public IntPtr p; public IntPtr q; }
[ComImport, Guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")] class Policy {}
[ComImport, Guid("F8679F50-850A-41CF-9C72-430F290290C8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface IPolicy { void a(); void b(); void c(); void d(); void e(); void f(); void g(); void h(); void i(); void j(); [PreserveSig] int SetDefaultEndpoint([MarshalAs(UnmanagedType.LPWStr)] string id, int role); [PreserveSig] int SetEndpointVisibility([MarshalAs(UnmanagedType.LPWStr)] string id, int visible); }
public static class Sound {
  public static string[] List() { var r = new List<string>(); var e = (IDevices)new Enumerator();
    for (int flow = 0; flow < 2; flow++) { IDevice d; string def = ""; if (e.GetDefaultAudioEndpoint(flow, 0, out d) == 0) d.GetId(out def); ICollection c; e.EnumAudioEndpoints(flow, 15, out c); uint n; c.GetCount(out n);
      for (uint i = 0; i < n; i++) { c.Item(i, out d); string id; int s; d.GetId(out id); d.GetState(out s); IStore p; d.OpenPropertyStore(0, out p); var k = new Key { fmt = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 14 }; Variant v; p.GetValue(ref k, out v);
        r.Add((flow == 0 ? "out" : "in") + "|" + s + "|" + (id == def ? "default" : "") + "|" + id + "|" + Marshal.PtrToStringUni(v.p)); } } return r.ToArray(); }
  public static int Default(string id) { int r = 0; for (int role = 0; role < 3; role++) r |= ((IPolicy)new Policy()).SetDefaultEndpoint(id, role); return r; }
  public static int Visible(string id, int on) { return ((IPolicy)new Policy()).SetEndpointVisibility(id, on); }
}'''


def ps(command):
    env = {n: v for n, v in os.environ.items() if n.upper() != "PSMODULEPATH"}        # else Windows' own PowerShell loads parts of the newer one
    script = Path("sound_call.ps1"); script.write_text("[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false\nAdd-Type -TypeDefinition @'\n" + SHARP + "\n'@\n" + command + "\n", encoding="utf-8-sig")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)
    return (r.stdout + r.stderr).strip("\ufeff \r\n")


def endpoints():
    """[(in or out, state 1 = there, 2 = disabled, 4 = gone, 8 = unplugged; default?, id, name)]"""
    return [(a, int(b), c == "default", d, e) for a, b, c, d, e in (x.split("|", 4) for x in ps("[Sound]::List()").splitlines() if x.count("|") >= 4)]


def make_default(id): return ps(f"[Sound]::Default('{id}')")
def unplug(id): return ps(f"[Sound]::Visible('{id}', 0)")
def plug_in(id): return ps(f"[Sound]::Visible('{id}', 1)")


def default(kind): return next((e for e in endpoints() if e[0] == kind and e[2]), None)


def level(name):
    """How much this microphone hears during the next three seconds, asked by a program that is started for it."""
    r = subprocess.run([sys.executable, "-c", f"""import numpy as np, sounddevice as s
i = next(n for n, d in enumerate(s.query_devices()) if d["name"] == {name!r} and d["max_input_channels"] and "DirectSound" in s.query_hostapis(d["hostapi"])["name"])
print(float(np.sqrt((s.rec(48000, samplerate=16000, channels=1, dtype="float32", device=i, blocking=True) ** 2).mean())))"""], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr.strip()[-200:])
    return float(r.stdout)
