#!/usr/bin/env python3
"""
YouTube upload permission lene ka helper (device flow).

Isse ek refresh token milta hai jo GitHub secret YT_REFRESH_TOKEN mein jata hai.
Chalane ka tarika:
  1. Google Cloud Console mein OAuth client banaiye (type: "TVs and Limited Input devices")
  2. YT_CLIENT_ID aur YT_CLIENT_SECRET env variables set karke ye script chalaiye
  3. Script ek URL aur code degi — phone/computer par khol ke code daaliye, Allow dabaiye
  4. Script refresh token print karegi (ya --out file mein likhegi)

Ye sirf ek baar karna hota hai.
"""
import argparse
import json
import os
import sys
import time

import requests

DEVICE_URL = "https://oauth2.googleapis.com/device/code"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="token.json", help="token yahan likha jayega")
    ap.add_argument("--client-id", default=os.environ.get("YT_CLIENT_ID", ""))
    ap.add_argument("--client-secret", default=os.environ.get("YT_CLIENT_SECRET", ""))
    args = ap.parse_args()

    if not (args.client_id and args.client_secret):
        print("YT_CLIENT_ID / YT_CLIENT_SECRET set nahi hain.", file=sys.stderr)
        return 2

    r = requests.post(DEVICE_URL, data={"client_id": args.client_id, "scope": SCOPE}, timeout=60)
    if r.status_code != 200:
        print(f"device code fail: {r.status_code} {r.text[:300]}", file=sys.stderr)
        return 1
    d = r.json()
    print("\n=== YOUTUBE PERMISSION ===")
    print(f"Is link ko kholiye: {d['verification_url']}")
    print(f"Aur ye code daaliye: {d['user_code']}")
    print(f"(code {d['expires_in'] // 60} minute tak valid hai)\n")

    interval = int(d.get("interval", 5))
    deadline = time.time() + int(d.get("expires_in", 1800))
    while time.time() < deadline:
        time.sleep(interval)
        t = requests.post(TOKEN_URL, data={
            "client_id": args.client_id,
            "client_secret": args.client_secret,
            "device_code": d["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        }, timeout=60)
        body = t.json()
        if t.status_code == 200:
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump({k: body.get(k) for k in
                           ("refresh_token", "access_token", "scope", "token_type")}, f)
            print(f"Refresh token mil gaya — {args.out} mein save ho gaya.")
            return 0
        err = body.get("error")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        print(f"fail: {err} {body.get('error_description', '')}", file=sys.stderr)
        return 1
    print("Timeout — permission nahi mili.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
