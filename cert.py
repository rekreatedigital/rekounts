"""Can an update keep its permissions for free? Two builds signed with one certificate made by ourselves. Throwaway check."""
from mac import *
from update import *

END = T0 + 5.6 * 60
CONF = """[req]
distinguished_name=dn
x509_extensions=v3
prompt=no
[dn]
CN=Rekounts test signing
[v3]
keyUsage=critical,digitalSignature
extendedKeyUsage=critical,codeSigning
basicConstraints=critical,CA:false
"""
WORK = Path("/tmp/e2e-cert"); CHAIN = str(WORK / "e2e.keychain-db")


def sign_both():
    """Make the certificate, sign the old and the new app with it, then forget it: a user's Mac has never seen it either."""
    here = os.getcwd(); WORK.mkdir(); (WORK / "c.cnf").write_text(CONF); os.chdir(WORK)
    sh("/usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config c.cnf -keyout c.key -out c.crt 2>&1 | tail -n 2; /usr/bin/openssl pkcs12 -export -inkey c.key -in c.crt -out c.p12 -passout pass:test")
    sh(f"security create-keychain -p test {CHAIN} && security unlock-keychain -p test {CHAIN} && security import c.p12 -k {CHAIN} -P test -T /usr/bin/codesign && security set-key-partition-list -S apple-tool:,apple: -s -k test {CHAIN} > /dev/null")
    sh(f"security list-keychains -d user -s {CHAIN} login.keychain-db; security find-identity {CHAIN}")
    trusted = False
    for tag, dmg in (("old", OLD), ("new", NEW)):
        m = f"/tmp/e2e-{tag}"; app = WORK / tag / "Rekounts.app"; app.parent.mkdir()
        sh(["hdiutil", "attach", "-nobrowse", "-readonly", "-noverify", "-mountpoint", m, str(dmg)], show=False); sh(["ditto", f"{m}/Rekounts.app", str(app)]); sh(["hdiutil", "detach", "-force", m], show=False)
        sign = ["codesign", "--force", "--sign", "Rekounts test signing", "--keychain", CHAIN, "--timestamp=none", str(app)]
        code, _ = sh(sign)
        if code and not trusted:
            say("signing needs the certificate to be trusted on the BUILD machine"); trusted = True
            sh("sudo security add-trusted-cert -d -r trustRoot -p codeSign -k /Library/Keychains/System.keychain c.crt"); sh(sign)
        sh(["codesign", "--verify", "--deep", "--strict", "--verbose=1", str(app)]); sh(f"codesign -d -r- -vvv {app} 2>&1 | grep -E '^CDHash|designated|Signature|Authority|flags'")
    if trusted: sh("sudo security remove-trusted-cert -d c.crt")
    sh(f"security list-keychains -d user -s login.keychain-db; security delete-keychain {CHAIN}; rm c.key c.p12 c.crt; ls; security find-identity -p codesigning"); os.chdir(here)


def put(tag):
    """Drag and Replace."""
    if Path(APP).exists(): sh(["rm", "-rf", "/Applications/Rekounts.app"])
    sh(["ditto", str(WORK / tag / "Rekounts.app"), APP]); say(f"installed {tag}; macOS will know it as:", requirement()[0])


def first_version():
    quit_app(); sh("killall 'System Settings' universalAccessAuthWarn UserNotificationCenter", show=False); sh(["tccutil", "reset", "All", BID]); set_config(model="small")
    put("old"); launch(); question("cert-first"); by_hand("cert"); quit_app(); launch(); all_allowed("own certificate: first version allowed by hand")


def updated_version():
    quit_app(); put("new"); grants("after replacing:"); launch(); question("cert-updated"); shot("cert-updated")
    all_allowed("own certificate: the update KEEPS its permissions"); dictate("cert-updated", **SHORT)


def long_and_hands_free():
    """The longer cases, with the standard model on Apple Silicon."""
    dictate("whole-clip"); after_the_paste(); dictate("33-seconds", times=3); set_config(sound_volume=0.05); dictate("hands-free", hands_free=True); history()


def fake_app():
    """Another program that only claims our name must NOT get the permissions."""
    quit_app(); c = Path("/tmp/e2e-fake/Rekounts.app"); c.parent.mkdir(); sh(["ditto", str(APP), str(c)])
    sh(["codesign", "--force", "--sign", "-", "-r", f'=designated => identifier "{BID}"', str(c)]); sh(["rm", "-rf", "/Applications/Rekounts.app"]); sh(["ditto", str(c), APP])
    say("the impostor is known as:", requirement()[0]); launch(); s = state(); check("own certificate: an impostor with our name gets nothing", isinstance(s, dict) and s.get("Accessibility") == "Needs access" and s.get("Input Monitoring") == "Needs access", s)


if __name__ == "__main__":
    for s in (machine, microphone, prepare, sign_both, first_version, updated_version, long_and_hands_free, fake_app):
        if time.time() < END: step(s)
        else: results.append((False, f"{s.__name__} not reached in time", ""))
    finish()
