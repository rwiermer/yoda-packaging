#!/usr/bin/env python3
"""Write DavRODS' empty lock database from the `xxd -a` hexdump that the Ansible role keeps in
roles/yoda_davrods/defaults/main.yml (yoda_davrods_empty_lock_database_data). Same bytes on every
distro: Python's dbm cannot be used because EL builds it against a different DBM backend.
Usage: lockdb-from-hexdump.py <defaults/main.yml> <output>"""
import re
import sys

text = open(sys.argv[1]).read()
block = re.search(r"yoda_davrods_empty_lock_database_data: \|\n((?:  .*\n)+)", text).group(1)
lines = [l.strip() for l in block.splitlines() if l.strip()]
out = bytearray()
prev = None
pending_repeat = False
for line in lines:
    if line == "*":
        pending_repeat = True
        continue
    off_s, rest = line.split(":", 1)
    off = int(off_s, 16)
    hexpart = rest[:41].replace(" ", "")
    data = bytes.fromhex(hexpart)
    if pending_repeat:
        while len(out) < off:
            out += prev
        pending_repeat = False
    if len(out) != off:
        sys.exit(f"bad offset {off_s}: have {len(out)}")
    out += data
    prev = data
open(sys.argv[2], "wb").write(bytes(out))
print(f"{sys.argv[2]}: {len(out)} bytes")
