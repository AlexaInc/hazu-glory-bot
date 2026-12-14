#!/usr/bin/env python3
"""ADB flow: pull a Free Fire guest account from an emulator, then
permanently clear (log out) that guest account so the emulator can
create a fresh one next time.

Flow:
  1. ask for the local ADB port (or pass it as argv / --port)
  2. adb connect 127.0.0.1:<port>
  3. find + pull the com.garena.msdk guest-account data from device
     storage (Device storage/com.garena.msdk and known fallbacks)
  4. parse guest uid + guest password, append to pulled_guests.json
  5. clear the guest account from the emulator (remove the guest data
     dirs + pm clear -> permanent logout of the account on this device)
  6. adb disconnect

Usage:
  python3 adb_guest_flow.py               # asks for the port
  python3 adb_guest_flow.py 5555          # port given directly
  python3 adb_guest_flow.py 5555 --no-clear   # pull only, keep session
  python3 adb_guest_flow.py 5555 --adb C:\\adb\\adb.exe   # custom adb path

Offline-safe module: import it for extract_guest_creds() in tests.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

PKG = "com.dts.freefireth"
GUEST_DIRS = [
    "/sdcard/com.garena.msdk",
    "/storage/emulated/0/com.garena.msdk",
    "/sdcard/Android/data/com.dts.freefireth/files/com.garena.msdk",
    "/sdcard/Android/data/com.dts.freefireth/files/garena",
]


def extract_guest_creds(text: str):
    """-> {'uid', 'password'} or None. Accepts the MSDK JSON shape
    {"guest_account_info": {"com.garena.msdk.guest_uid": ...,
    "com.garena.msdk.guest_password": ...}} and any text containing the
    same keys (json or regex fallback)."""
    if not text:
        return None
    # 1) JSON shapes
    try:
        j = json.loads(text)
    except Exception:
        j = None
    if j is not None:
        nodes = []
        if isinstance(j, dict):
            nodes.append(j)
            for v in j.values():
                if isinstance(v, dict):
                    nodes.append(v)
        for n in nodes:
            uid = str(n.get("com.garena.msdk.guest_uid")
                     or n.get("guest_uid") or "").strip()
            pwd = str(n.get("com.garena.msdk.guest_password")
                      or n.get("guest_password") or "").strip()
            if uid.isdigit() and pwd:
                return {"uid": uid, "password": pwd}
    # 2) regex fallback (file may be a pref dump / mixed text)
    m_uid = re.search(r'guest_uid"?\s*[:=]\s*"?(\d{6,15})', text)
    m_pw = re.search(r'guest_password"?\s*[:=]\s*"?([0-9A-Fa-f]{16,128})',
                     text)
    if m_uid and m_pw:
        return {"uid": m_uid.group(1), "password": m_pw.group(1)}
    return None


class Adb:
    def __init__(self, adb_path="adb", serial=None):
        self.adb = adb_path
        self.serial = serial

    def run(self, *args, timeout=60):
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=timeout)
        except FileNotFoundError:
            sys.exit(f"[ERR] adb not found: {self.adb!r} — install "
                     f"platform-tools or pass --adb <path>")
        except subprocess.TimeoutExpired:
            return "", f"timeout after {timeout}s"
        return (r.stdout or ""), (r.stderr or "")

    def shell(self, cmd, timeout=60):
        out, err = self.run("shell", cmd, timeout=timeout)
        return out, err


def _find_guest_files(adb: Adb):
    """-> [(remote_path, size)] across the known guest-data dirs."""
    found = []
    for d in GUEST_DIRS:
        out, _ = adb.shell(f"find {d} -type f 2>/dev/null")
        for line in out.splitlines():
            p = line.strip()
            if p:
                found.append(p)
    return found


def _pull_file(adb: Adb, remote: str, local_dir: str) -> str:
    os.makedirs(local_dir, exist_ok=True)
    base = remote.replace("/", "_").lstrip("_")[-80:]
    local = os.path.join(local_dir, base)
    out, err = adb.run("pull", remote, local, timeout=90)
    if os.path.exists(local):
        return local
    print(f"    [warn] pull failed: {(out + err).strip()[:160]}")
    return ""


def _read_text(path: str) -> str:
    try:
        with open(path, "rb") as f:
            raw = f.read()
        for enc in ("utf-8", "utf-16", "latin-1"):
            try:
                return raw.decode(enc)
            except Exception:
                continue
    except Exception:
        pass
    return ""


def main():
    ap = argparse.ArgumentParser(
        description="Pull guest account data over ADB, then permanently "
                    "clear the guest account from the emulator.")
    ap.add_argument("port", nargs="?", default=None,
                    help="local emulator ADB port (e.g. 5555)")
    ap.add_argument("--adb", default="adb", help="path to the adb binary")
    ap.add_argument("--no-clear", action="store_true",
                    help="pull only — do NOT clear the guest account")
    ap.add_argument("--out", default="pulled_guests.json",
                    help="json file appended with pulled credentials")
    ap.add_argument("--pull-dir", default="pulled_guest_data",
                    help="directory for the raw pulled data files")
    a = ap.parse_args()

    port = (a.port or "").strip() or input(
        "Local ADB port (e.g. 5555): ").strip()
    if not port.isdigit():
        sys.exit("[ERR] port must be numeric")
    serial = f"127.0.0.1:{port}"
    adb = Adb(a.adb, serial)

    # 2) connect
    print(f"[*] adb connect {serial}")
    r = subprocess.run([a.adb, "connect", serial], capture_output=True,
                       text=True)
    msg = (r.stdout or r.stderr or "").strip()
    print(f"    {msg}")
    if r.returncode != 0 or "cannot" in msg.lower() or "failed" in msg.lower():
        sys.exit("[ERR] adb connect failed — is the emulator running with "
                 "this port? (emulator settings -> ADB / console port)")

    try:
        # verify the device is authorized
        devs, _ = adb.run("devices")
        if serial not in devs:
            sys.exit(f"[ERR] {serial} not listed as a device:\n{devs}\n"
                     f"check 'adb devices' authorization on the emulator")
        print("[*] device connected")

        # 3) locate guest data
        print("[*] looking for guest account data "
              "(Device storage/com.garena.msdk)...")
        files = _find_guest_files(adb)
        if not files:
            print("[!] no guest data files found in known locations — "
                  "create a guest account in the game first, then retry")
        creds = None
        saved = []
        for remote in files:
            local = _pull_file(adb, remote, a.pull_dir)
            if not local:
                continue
            saved.append(local)
            text = _read_text(local)
            c = extract_guest_creds(text)
            if c and not creds:
                creds = c
                print(f"[OK] guest account found in {remote}")

        # 4) record credentials
        if creds:
            entry = {"uid": creds["uid"], "password": creds["password"],
                     "serial": serial, "pulled_at": time.strftime(
                         "%Y-%m-%d %H:%M:%S"),
                     "source_files": saved[:4]}
            existing = []
            if os.path.exists(a.out):
                try:
                    with open(a.out, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, list):
                        existing = loaded
                except Exception:
                    existing = []
            if not any(str(x.get("uid")) == creds["uid"]
                       for x in existing if isinstance(x, dict)):
                existing.append(entry)
                with open(a.out, "w", encoding="utf-8") as f:
                    json.dump(existing, f, indent=2)
            print("\n===== GUEST ACCOUNT =====")
            print(f"uid:      {creds['uid']}")
            print(f"password: {creds['password']}")
            print(f"saved ->  {os.path.abspath(a.out)}")
            print("Add it in the dashboard: Account -> Add Account "
                  "(Login as: Emulator, region of this account)")
        else:
            print("[!] could not parse uid/password from the pulled files — "
                  "raw files kept in " + a.pull_dir)

        # 5) clear guest account (permanent logout on this emulator)
        if a.no_clear:
            print("[*] --no-clear: leaving the guest account in place")
        else:
            print("[*] clearing guest account from the emulator "
                  "(permanent logout)...")
            for d in GUEST_DIRS:
                adb.shell(f"rm -rf {d}")
            out, err = adb.shell(f"pm clear {PKG}")
            res = (out + err).strip()
            print(f"    pm clear {PKG}: {res or '(no output)'}")
            if "Success" in res:
                print("[OK] guest account removed — the game will offer "
                      "'Create Guest Account' on next launch")
            else:
                print("[!] pm clear did not report Success — the guest "
                      "session may still exist; clear app data manually "
                      "if the old account still appears")
    finally:
        # 6) disconnect
        print(f"[*] adb disconnect {serial}")
        subprocess.run([a.adb, "disconnect", serial], capture_output=True,
                       text=True)
        print("[*] done")


if __name__ == "__main__":
    main()
