#!/usr/bin/env python3
"""OB56 register diagnostic — run on WINDOWS after `git pull`.

Prints ONLY status codes / pass-fail. No keys, tokens, passwords.

Usage:  python home_probe.py
"""
import sys, os, json, time, uuid, hmac, hashlib, random, string
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def section(t):
    print(f"\n=== {t} ===")

def main():
    import requests, urllib3
    urllib3.disable_warnings()
    from guest_generator import (GarenaClient, Config, fetch_version_config,
                                 build_register_ua, create_proto, pad,
                                 FIELD_22, KEYSTREAM, DEVICES)

    section("1) ver.php (correct params)")
    rel, gv, login_url, gop, app_ver = fetch_version_config("BD")
    print(f"  release={rel} game_version={gv} login={login_url} app={app_ver}")

    section("2) Garena guest:register (OAuth)")
    sess = requests.Session()
    api = GarenaClient(sess)
    dev = random.choice(DEVICES)
    ua = build_register_ua(dev, "en", "BD")
    body = {"app_id": Config.APP_ID, "client_type": 2, "password": "Qwerty123!", "source": 2}
    ds = json.dumps(body, separators=(",", ":"))
    sig = hmac.new(Config.API_SECRET_KEY.encode(), ds.encode(), hashlib.sha256).hexdigest()
    try:
        r = sess.post(Config.URL_GUEST_REGISTER, headers={
            "Host": "100067.connect.garena.com", "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": ua, "Authorization": f"Signature {sig}"},
            data=ds, verify=False, timeout=15)
        uid = (r.json().get("data") or {}).get("uid")
        print(f"  HTTP {r.status_code} uid={'ok' if uid else 'none'}")
    except Exception as e:
        print(f"  EXC {e}"); uid = None

    if not uid:
        print("STOP: guest register failed here too (Garena OAuth level)"); return

    section("3) token:grant")
    time.sleep(1)
    try:
        r = sess.post(Config.URL_TOKEN_GRANT, headers={
            "Host": "100067.connect.garena.com", "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8", "User-Agent": ua},
            json={"uid": uid, "password": "Qwerty123!", "client_id": Config.APP_ID,
                  "client_secret": Config.CLIENT_SECRET, "client_type": 2,
                  "response_type": "token", "device_id": "Google|" + str(uuid.uuid4())},
            verify=False, timeout=15)
        d = (r.json().get("data") or {})
        open_id, access_token = d.get("open_id"), d.get("access_token")
        print(f"  HTTP {r.status_code} token={'ok' if access_token else 'none'}")
    except Exception as e:
        print(f"  EXC {e}"); access_token = None

    if not access_token:
        print("STOP: token grant failed here too"); return

    section("4) MajorRegister  <== THE TEST")
    base = login_url.rstrip("/")
    url = f"{base}/MajorRegister"
    host = base.replace("https://", "").split("/")[0]
    f14 = bytes(ord(c) ^ KEYSTREAM[i % 32] for i, c in enumerate(open_id))
    fields = {1: "HZU" + "".join(random.choices(string.ascii_uppercase + string.digits, k=5)),
              2: access_token, 3: open_id, 5: 102000007, 6: 4, 7: 1, 13: 1, 14: f14,
              15: "BD", 16: 1, 19: "Google|" + str(uuid.uuid4()), 20: gv, 21: 1, 22: FIELD_22}
    from Crypto.Cipher import AES
    c = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
    payload = c.encrypt(pad(create_proto(fields), 16))
    hdrs = {"Host": host, "Accept": "*/*", "Accept-Encoding": "deflate, gzip",
            "Authorization": "Bearer ", "Content-Type": "application/x-www-form-urlencoded",
            "ReleaseVersion": rel,
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "X-GA": "v1 1", "X-GA-SV": str(int(time.time())),
            "X-Unity-Version": Config.UNITY_VERSION}
    try:
        r = sess.post(url, headers=hdrs, data=payload, verify=False, timeout=15)
        print(f"  HTTP {r.status_code}  body[:60]={r.text[:60]!r}")
        if r.status_code == 200:
            print("  VERDICT: REGISTER WORKS from this network -> server-side OK,")
            print("           sandbox IP/edge is the blocker.")
        elif r.status_code == 500:
            print("  VERDICT: 500 from HOME IP too -> NOT an IP block; payload/schema")
            print("           or server handler issue for all non-official clients.")
        else:
            print(f"  VERDICT: different code ({r.status_code}) -> progress, inspect body.")
    except Exception as e:
        print(f"  EXC {e}")

if __name__ == "__main__":
    main()
