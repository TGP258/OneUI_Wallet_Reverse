#!/usr/bin/env python3
"""Locate Samsung Wallet network endpoints and their apiCode in a set of dex files.

Strategy
--------
1. Scan the string table once and keep API-path candidates (known roots only).
2. Decode each method's code units with the correct Dalvik instruction widths,
   so only genuine const-string references are matched.
3. Record the integer constants that appear in the same method, which is where
   the apiCode is materialised.

Usage
-----
    python dex_api_map.py <dex-dir> [--format md|json|list] [--out FILE]

Read-only: no dex file is modified.
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dexlocate import Dex  # noqa: E402

# Instruction width in 16-bit code units, indexed by opcode.
WIDTH = [
    1, 1, 2, 3, 1, 2, 3, 1, 2, 3, 1, 1, 1, 1, 1, 1,   # 0x00-0x0f
    1, 1, 1, 2, 3, 2, 2, 3, 5, 2, 2, 3, 2, 1, 1, 2,   # 0x10-0x1f
    2, 1, 2, 2, 3, 3, 3, 1, 1, 2, 3, 3, 3, 2, 3, 3,   # 0x20-0x2f
    3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1,   # 0x30-0x3f
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0x40-0x4f
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0x50-0x5f
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3,   # 0x60-0x6f
    3, 3, 3, 1, 3, 3, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1,   # 0x70-0x7f
    1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1,   # 0x80-0x8f
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0x90-0x9f
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0xa0-0xaf
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0xb0-0xbf
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0xc0-0xcf
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,   # 0xd0-0xdf
    2, 2, 2, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2,   # 0xe0-0xef
    2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 4, 4, 3, 3, 3, 2,   # 0xf0-0xff
]

API_ROOTS = (
    "payment/", "shpmt/", "transcardcmn/", "sptsm/", "smps_server_sems_api/",
    "spay/", "cup-adapter/", "wdt/", "identity/", "nfcos/",
)


def is_api_path(s):
    if not s or len(s) > 160 or " " in s or s.startswith("L"):
        return False
    if s.startswith("http") or ".html" in s or ".js" in s:
        return False
    if not s.startswith(API_ROOTS):
        return False
    return s.count("/") >= 1


def candidate_indices(dex):
    out = {}
    for i in range(dex.string_ids_size):
        s = dex.string(i)
        if is_api_path(s):
            out[i] = s
    return out


def decode(dex, code_off, sidxs):
    """Walk the instruction stream; return (matched string indices, int constants)."""
    import struct
    d = dex.data
    insns_size = struct.unpack_from("<I", d, code_off + 12)[0]
    p = code_off + 16
    end = p + insns_size * 2
    refs, ints = set(), []
    while p + 2 <= end:
        op = d[p]
        if op == 0x1A:                                   # const-string
            sidx = struct.unpack_from("<H", d, p + 2)[0]
            if sidx in sidxs:
                refs.add(sidx)
        elif op == 0x1B:                                 # const-string/jumbo
            sidx = struct.unpack_from("<I", d, p + 2)[0]
            if sidx in sidxs:
                refs.add(sidx)
        elif op == 0x12:                                 # const/4
            ints.append(struct.unpack_from("<b", d, p + 2)[0])
        elif op == 0x13:                                 # const/16
            ints.append(struct.unpack_from("<h", d, p + 2)[0])
        elif op == 0x14:                                 # const
            ints.append(struct.unpack_from("<i", d, p + 2)[0])
        elif op == 0x15:                                 # const/high16
            ints.append(struct.unpack_from("<h", d, p + 2)[0] << 16)
        p += WIDTH[op] * 2
    return refs, ints


def method_hits(dex, sidxs):
    for _midx, cname, mname, desc, code_off in dex.methods():
        if not code_off:
            continue
        refs, ints = decode(dex, code_off, sidxs)
        for r in refs:
            codes = [v for v in ints if 100 <= v <= 99999]
            yield sidxs[r], cname, mname, desc, sorted(set(codes))


def scan(dex_dir):
    seen, rows = set(), []
    paths = sorted(glob.glob(os.path.join(dex_dir, "classes*.dex")),
                   key=lambda p: (len(p), p))
    for path in paths:
        dex = Dex(path)
        sidxs = candidate_indices(dex)
        if not sidxs:
            continue
        for api, cname, mname, desc, codes in method_hits(dex, sidxs):
            key = (api, cname, mname, desc)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "endpoint": api,
                "class": cname.lstrip("L").rstrip(";").replace("/", "."),
                "method": mname,
                "descriptor": desc,
                "api_codes": codes,
                "dex": os.path.basename(path),
            })
    rows.sort(key=lambda r: (r["endpoint"], r["class"], r["method"]))
    return rows


def to_markdown(rows):
    lines = ["| Endpoint | Class | Method | apiCode |",
             "| --- | --- | --- | --- |"]
    for r in rows:
        codes = ", ".join(str(c) for c in r["api_codes"]) or "-"
        lines.append("| `%s` | `%s` | `%s` | %s |" % (
            r["endpoint"], r["class"].split(".")[-1], r["method"], codes))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dex_dir")
    ap.add_argument("--format", default="md", choices=("md", "json", "list"))
    ap.add_argument("--out")
    args = ap.parse_args()

    rows = scan(args.dex_dir)
    if args.format == "md":
        text = to_markdown(rows)
    elif args.format == "json":
        text = json.dumps(rows, ensure_ascii=False, indent=2)
    else:
        text = "\n".join("%-58s %s.%s%s  codes=%s" % (
            r["endpoint"], r["class"].split(".")[-1], r["method"],
            r["descriptor"], r["api_codes"]) for r in rows)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print("wrote %s (%d rows)" % (args.out, len(rows)))
    else:
        print(text)


if __name__ == "__main__":
    main()
