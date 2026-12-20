#!/usr/bin/python3
"""zvukar-save (root, via sudo): atomically write stdin to a file in
/boot/firmware/zvukar/ on the read-only FAT boot partition.
usage: sudo zvukar-save /boot/firmware/zvukar/config.json < data.json
"""
import fcntl
import json
import os
import subprocess
import sys

ALLOWED_DIR = "/boot/firmware/zvukar"
MOUNT = "/boot/firmware"


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    path = os.path.realpath(sys.argv[1])
    if os.path.dirname(path) != ALLOWED_DIR or not path.endswith(".json"):
        print("path not allowed", file=sys.stderr)
        return 2
    data = sys.stdin.buffer.read(1 << 20)
    try:
        json.loads(data.decode("utf-8"))
    except ValueError:
        print("not json", file=sys.stderr)
        return 2
    lock = open("/run/zvukar-boot.lock", "w")       # shared with zvukar-diag
    fcntl.flock(lock, fcntl.LOCK_EX)
    was_ro = "ro" in open("/proc/mounts").read().split(" %s " % MOUNT)[1].split()[1].split(",") \
        if " %s " % MOUNT in open("/proc/mounts").read() else False
    if was_ro:
        subprocess.run(["mount", "-o", "remount,rw", MOUNT], check=True)
    try:
        os.makedirs(ALLOWED_DIR, exist_ok=True)
        tmp = path + ".new"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            with open(path, "rb") as src, open(path + ".bak", "wb") as dst:
                dst.write(src.read())
                dst.flush()
                os.fsync(dst.fileno())
        os.replace(tmp, path)
        os.sync()
    finally:
        if was_ro:
            subprocess.run(["mount", "-o", "remount,ro", MOUNT], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
