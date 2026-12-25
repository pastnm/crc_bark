"""Shared transport, configuration and notification handling. No remote code."""
import json
import os
from pathlib import Path
import random
import re
import shlex
import subprocess
import time

LIB = Path("Library")
DRY = os.getenv("DRY_RUN") == "1"


class Unavailable(Exception):
    """A single upstream could not be checked."""


class DeliveryError(Exception):
    pass


def get(url, *headers):
    # Never send the Bark secret or checkout credentials to a monitored host.
    cmd = ["curl", "-q", "-fsSL", "--max-redirs", "5", "--proto", "=https,http",
           "--connect-timeout", "6", "--max-time", "25", "--max-filesize", "67108864",
           "--write-out", "%{stderr}%{http_code}"]
    for header in headers:
        cmd.extend(["-H", header])
    for attempt in range(4):
        proc = subprocess.run(cmd + ["--", url], capture_output=True, env={"PATH": os.environ["PATH"]})
        status = proc.stderr[-3:].decode("ascii", "replace")
        if proc.returncode == 0 and status == "200" and proc.stdout:
            if b"api capacity exceeded" not in proc.stdout[:2048].lower():
                return proc.stdout
            status = "429"
        if status in {"400", "401", "403", "404", "410", "451"}:
            break
        if attempt < 3:
            print(f"HTTP {status}, retry {attempt + 1}/3")
            time.sleep(2 ** (attempt + 1) + random.random())
    raise Unavailable(f"HTTP {status} (curl {proc.returncode})")


def options(base, overrides):
    result = base.copy()
    for name, value in overrides.items():
        if isinstance(value, dict):
            result[name] = options(result.get(name, {}), value)
        elif value is not None:
            result[name] = value
    return result


def devices(raw):
    # Existing secrets use "-k device1 -k device2". Also allow a bare key.
    args = shlex.split(raw)
    if len(args) == 1 and not args[0].startswith("-"):
        args.insert(0, "-k")
    if not args or len(args) % 2 or any(x not in ("-k", "--key") for x in args[::2]):
        raise DeliveryError("Invalid Bark key format")
    keys = args[1::2]
    if any(not re.fullmatch(r"[\w.-]+", key) for key in keys):
        raise DeliveryError("Invalid Bark device key")
    return keys


def notify(cfg, title, body, icon="", url=""):
    payload = dict(title=title, body=body, group=cfg["group"], sound=cfg["sound"],
                   level=cfg["level"], isArchive=cfg["is_archive"])
    if icon:
        payload["icon"] = icon
    if url:
        payload["url"] = url
    if DRY:
        print("Preview:", json.dumps(payload, ensure_ascii=False)[:350])
        return
    keys = devices(os.environ["_KEY"])
    if len(keys) == 1:
        payload["device_key"] = keys[0]
    else:
        payload["device_keys"] = keys
    host = cfg.get("server") or "api.day.app"
    if not re.fullmatch(r"[\w.-]+(:[0-9]+)?", host):
        raise DeliveryError("Invalid Bark host")
    # POST only once. Never log command input, raw response or authentication data.
    proc = subprocess.run(
        ["curl", "-q", "-fsS", "--max-time", "25", "-H", "Content-Type: application/json",
         "--data-binary", "@-", f"https://{host}/push"],
        input=json.dumps(payload).encode(), capture_output=True, env={"PATH": os.environ["PATH"]})
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        result = None
    if proc.returncode or not isinstance(result, dict) or result.get("code") != 200:
        raise DeliveryError("Bark delivery not confirmed")
    print("Bark accepted")


def run(kind, check):
    cfg = json.loads((LIB / f"Preferences/com.nan.{kind}.js").read_text())
    if not cfg["enable"]:
        return
    if not DRY:
        devices(os.environ.get("_KEY", ""))
        print("Bark configuration OK")
    entries = [e for e in cfg[{"crc": "source", "cac": "app"}[kind]] if e.get("enable", 1)]
    good = failures = 0
    for i, item in enumerate(entries):
        if i and kind == "cac":
            time.sleep(random.uniform(3, 6))
        try:
            print("Checking", item["url"])
            check(options(cfg, item))
            good += 1
        except Unavailable as exc:
            print(f"::warning::{item['url']} — {exc}")
        except DeliveryError as exc:
            failures += 1
            print(f"::error::{item['url']} — {exc}")
    print(f"Checked {good}/{len(entries)}, delivery failures: {failures}")
    if failures or not good:
        raise SystemExit(1)
