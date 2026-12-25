"""Monitor Debian indexes while keeping the original CSV and URL identities."""
import bz2
import gzip
import hashlib
import lzma
import os
import re
import subprocess
import zlib

from common import DRY, LIB, Unavailable, get, notify, run

MOVED = {"https://m4fn3.github.io/repo": "https://mafu.dev"}
HEADERS = ("User-Agent: Sileo/2.5 CoreFoundation/1858.112 Darwin/23.0.0",
           "X-Firmware: 17.0", "X-Machine: iPhone14,3", "Sec-CH-UA-Platform: iphoneos")
HEADER = "Package,Name,Version,Architecture"


def parse(data, arch):
    lines = []
    # Keep the legacy descending lexical version/architecture ordering.
    for block in data.decode("utf8", "replace").replace("\r", "").split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, sep, value = line.partition(": ")
            if sep and key in {"Package", "Version", "Name", "Architecture"}:
                fields[key] = value.split(": ")[0].replace(",", "")
        package = fields.get("Package")
        version = fields.get("Version")
        platform = fields.get("Architecture", "")
        if not package or not version:
            continue
        if arch.startswith("iphoneos-") and platform not in ("all", arch):
            continue
        name = fields.get("Name") or package
        lines.append(",".join((package, name, version, platform)))
    # The old workflow used GNU sort with the whole tail (including arch)
    # as its reverse key. Changing collation would generate spurious alerts.
    ordered = subprocess.run(
        ["sort", "-t,", "-k1,1", "-k3r"], input="\n".join(lines).encode(),
        stdout=subprocess.PIPE, check=True,
        env={"PATH": os.environ["PATH"], "LC_ALL": "en_US.UTF-8",
             "TMPDIR": os.environ.get("TMPDIR", ".")})
    rows = {}
    for line in ordered.stdout.decode().split("\n"):
        if line:
            package, name, version, platform = line.split(",", 3)
            rows.setdefault(package, (name, version, platform))
    if not rows:
        raise Unavailable("empty or invalid Packages")
    return rows


def zstd(data):
    return subprocess.run(["zstd", "-dc"], input=data, capture_output=True, check=True).stdout


def index(base, arch):
    errors = []
    for suffix, decode in [(".zst", zstd), (".xz", lzma.decompress), (".bz2", bz2.decompress),
                           (".gz", gzip.decompress), ("", bytes)]:
        try:
            raw = get(base + "/Packages" + suffix, *HEADERS)
            return parse(decode(raw), arch)
        except (Unavailable, OSError, EOFError, lzma.LZMAError, zlib.error,
                ValueError, subprocess.CalledProcessError) as exc:
            errors.append(str(exc))
    raise Unavailable(f"No usable Packages index ({errors[-1]})")


def changes(old, new, cfg):
    sections = {"up": [], "add": [], "del": []}
    for package in sorted(old.keys() | new.keys()):
        before, after = old.get(package), new.get(package)
        row = after or before
        label = row[0] if cfg["use_name"] else package
        if before and after:
            if before[1] != after[1]:
                sections["up"].append(f"{label} {before[1]} -> {after[1]}")
        else:
            sections["add" if after else "del"].append(f"{label} {row[1]}")
    return "\n".join(cfg["bark"]["body"][key] + "\n" + "\n".join(lines)
                     for key, lines in sections.items() if lines)


def send(base, cfg, body):
    bark = cfg["bark"]
    origin = base + "/"
    if "repo_name" in bark["title"]:
        try:
            release = get(base + "/Release", *HEADERS).decode("utf8", "replace")
            match = re.search(r"^Origin:\s*(.+)$", release, re.M)
            if match:
                origin = match[1].strip()
        except Unavailable:
            pass
    icon = bark.get("icon")
    if not icon:
        for size in ("@3x", "@2x", ""):
            url = f"{base}/CydiaIcon{size}.png"
            try:
                if get(url, *HEADERS).startswith(b"\x89PNG"):
                    icon = url
                    break
            except Unavailable:
                pass
    notify(bark, bark["title"].replace("repo_name", origin), body, icon)


def check(cfg):
    original = cfg["url"].rstrip("/")
    base = MOVED.get(original, original)
    key = hashlib.sha256((original + "\n").encode()).hexdigest()
    path = LIB / "Caches/com.nan.crc" / (key + ".csv")
    new = index(base, cfg["filter_architecture"])
    print(base, len(new), "packages")
    if path.exists():
        old = {}
        for line in path.read_text(errors="replace").rstrip("\n").split("\n")[1:]:
            package, name, version, arch = line.split(",", 3)
            if package:
                old[package] = (name, version, arch)
        if len(new) * 2 < len(old):
            raise Unavailable("suspiciously short index")
        body = changes(old, new, cfg)
        if not body:
            return
        send(base, cfg, body)
    if not DRY:
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [",".join((pkg, *new[pkg])) for pkg in new]
        path.write_text("\n".join([HEADER, *rows, ""]))


if __name__ == "__main__":
    run("crc", check)
