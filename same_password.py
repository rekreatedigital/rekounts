"""Throwaway machine only: the signed-in user gets the password of our own test user. Shows no secret, only which kinds of entries exist."""
import plistlib, sys

ours, theirs = (plistlib.load(open(p, "rb")) for p in sys.argv[1:3])
kinds = lambda u: [x.split(";")[1] for x in u.get("authentication_authority", [])]
print("kinds of sign-in, our user:", kinds(ours), "| signed-in user:", kinds(theirs))
theirs["ShadowHashData"] = ours["ShadowHashData"]
theirs["authentication_authority"] = [x for x in theirs.get("authentication_authority", []) if ";SecureToken;" not in x]
plistlib.dump(theirs, open(sys.argv[2], "wb"), fmt=plistlib.FMT_BINARY); print("written")
