#!/usr/bin/env python3
"""Copy custom palette files from one WLED controller to others.

Usage:
  python3 scripts/sync_wled_palettes.py --source 192.168.1.230 \
      --target 192.168.1.217 [--slots 24] [--dry-run]

WLED stores custom palettes as palette0.json, palette1.json ... on the device
filesystem. They are copied via the /upload endpoint (multipart field "data").
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

TIMEOUT = 10
BOUNDARY = "----HolidayLightSyncBoundary"


def get_json(host: str, path: str) -> dict:
    with urllib.request.urlopen(f"http://{host}{path}", timeout=TIMEOUT) as response:
        return json.load(response)


def upload(host: str, filename: str, content: bytes) -> None:
    body = (
        f"--{BOUNDARY}\r\n"
        f'Content-Disposition: form-data; name="data"; filename="{filename}"\r\n'
        "Content-Type: application/json\r\n\r\n"
    ).encode() + content + f"\r\n--{BOUNDARY}--\r\n".encode()
    request = urllib.request.Request(
        f"http://{host}/upload",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="WLED host to copy palettes from")
    parser.add_argument("--target", action="append", required=True, help="WLED host to copy to (repeatable)")
    parser.add_argument("--slots", type=int, default=24, help="Number of palette slots to scan")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be copied")
    args = parser.parse_args()

    copied = 0
    for slot in range(args.slots):
        name = f"palette{slot}.json"
        try:
            palette = get_json(args.source, f"/{name}")
        except (urllib.error.URLError, ValueError):
            continue
        if not palette.get("n") or not palette.get("palette"):
            continue
        content = json.dumps(palette, separators=(",", ":")).encode()
        for target in args.target:
            if args.dry_run:
                print(f"would copy slot {slot} ({palette['n']}) -> {target}")
                continue
            try:
                upload(target, name, content)
                current = get_json(target, f"/{name}")
            except Exception as err:  # noqa: BLE001 - report and continue
                print(f"FAILED slot {slot} -> {target}: {err}", file=sys.stderr)
                continue
            if current.get("n") == palette.get("n"):
                copied += 1
                print(f"copied slot {slot} ({palette['n']}) -> {target}")
            else:
                print(f"VERIFY FAILED slot {slot} -> {target}", file=sys.stderr)

    print(f"Done: {copied} palette file(s) copied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
