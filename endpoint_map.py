#!/usr/bin/env python3
"""Endpoint map — repeatable zero-state classification of every known
Garena auth candidate (hosts x paths x ReleaseVersion).

Classes (see OB56_REVERSAL_NOTES.md §32.2):
  gate500     = OB56 gate (digit X-GA-SV -> 500 + 64B MAC envelope)
  SignError1  = OB56 credential path, X-GA-SV sign wall
  503-no-...  = OB55 legacy pool (drained since 2026-12-18)
  401-auth    = session path (sign-free; needs game jwt Bearer)
  500-app     = app path, needs valid payload
  200         = public path
  404         = router: path does not exist
  EXC/DNS     = host unreachable

Run on demand to detect ANY change (new path, sign dropped, pool back):
a diff against §32.2 baseline means Garena moved — re-evaluate.

Zero-state only: empty bodies, no credentials, no accounts.
"""
import ssl
import sys
import time
import urllib.error
import urllib.request

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

HOSTS = [
    "loginbp.ppmainecoonghj.com",
    "clientbp.ppmainecoonghj.com",
    "clientbp.freefireind.in",
    "client.us.freefiremobile.com",
    "login.advance.freefiremobile.com",
]
PATHS = [
    "/MajorLogin", "/Login", "/MajorRegister", "/ChooseNewbieChoice",
    "/GetLoginData", "/ChooseRegion", "/Ping", "/GiveAccountNewbieRoles",
    "/SelectPresetLoadout", "/GetPlayerPersonalShow", "/Logout",
    "/NoSuchPathProbe",
]


def classify(host, path, rv):
    hdr = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, "
                      "libcurl/8.5.0-DEV)",
        "Content-Type": "application/x-www-form-urlencoded",
        "ReleaseVersion": rv,
        "X-GA": "v1 1",
        "X-GA-SV": "1.135.4" if rv == "OB56" else str(int(time.time())),
        "X-Unity-Version": "2018.4.12f1",
    }
    url = f"https://{host}{path}"
    try:
        req = urllib.request.Request(url, data=b"", method="POST", headers=hdr)
        with urllib.request.urlopen(req, timeout=8, context=ctx) as r:
            body = r.read()
            return f"HTTP{r.status}" + (":len%d" % len(body))
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read(200)
        except Exception:
            pass
        if b"No server is available" in body:
            return "503-no-backend"
        if e.code == 500 and len(body) == 65:
            return "gate500"
        if b"SignError1" in body:
            return "SignError1"
        if e.code == 401:
            return "401-auth"
        if e.code == 404:
            return "404"
        if e.code == 500:
            return "500-app"
        return f"HTTP{e.code}:len{len(body)}"
    except Exception as ex:
        name = type(ex).__name__
        if "gaierror" in name or "NameResolution" in name:
            return "DNS-FAIL"
        return f"EXC:{name}"


def main():
    failures = 0
    for host in HOSTS:
        print(f"== {host}")
        for rv in ("OB56", "OB55"):
            cells = []
            for path in PATHS:
                c = classify(host, path, rv)
                cells.append(f"{path}={c}")
                if c.startswith("EXC") or c == "DNS-FAIL":
                    failures += 1
            print(f"  [{rv}] " + "  ".join(cells))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
