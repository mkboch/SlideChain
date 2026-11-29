"""Re-verify the original source files against data_manifests/original_sha256.tsv (read-only over the source root).

Checks every manifest entry (SHA-256 and size), reports files under `Lecture N/` that are not in the manifest, and counts the
production inputs (Images/SlideK.JPG + Texts/SlideK.txt pairs). Exit status 1 on any mismatch, missing or unlisted file.

Usage: python3 -I scripts/verify_source_manifest.py data_manifests/original_sha256.tsv <report.json> [--lectures 1 2 ...]
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time


def sha256(path, bufsize=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(bufsize):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("report")
    ap.add_argument("--lectures", type=int, nargs="*", help="restrict to these lectures (top-level files are then skipped)")
    a = ap.parse_args()
    lines = open(a.manifest, encoding="utf-8").read().splitlines()
    root = re.search(r"root=(\S+)", lines[0]).group(1)
    entries = [l.split("\t") for l in lines[2:] if l]
    lec_of = lambda rel: int(m.group(1)) if (m := re.match(r"^Lecture (\d+)/", rel)) else None  # noqa: E731
    if a.lectures:
        entries = [e for e in entries if lec_of(e[3]) in a.lectures]
    listed = {e[3] for e in entries}
    mismatched, missing = [], []
    for digest, size, _mtime, rel in entries:
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            missing.append(rel)
        elif os.path.getsize(p) != int(size) or sha256(p) != digest:
            mismatched.append(rel)
    lectures = a.lectures or sorted({lec_of(r) for r in listed if lec_of(r)})
    unlisted, inputs = [], {}
    for lec in lectures:
        base = os.path.join(root, f"Lecture {lec}")
        for dp, dns, fns in os.walk(base):
            dns.sort()
            for fn in fns:
                rel = os.path.relpath(os.path.join(dp, fn), root)
                if rel not in listed:
                    unlisted.append(rel)
        imgs = {int(m.group(1)) for f in os.listdir(os.path.join(base, "Images")) if (m := re.match(r"^Slide(\d+)\.jpe?g$", f, re.I))}
        txts = {int(m.group(1)) for f in os.listdir(os.path.join(base, "Texts")) if (m := re.match(r"^Slide(\d+)\.txt$", f))}
        inputs[lec] = {"images": len(imgs), "texts": len(txts), "unpaired": sorted(imgs ^ txts)}
    report = {"manifest": a.manifest, "manifest_sha256": sha256(a.manifest), "root": root, "checked_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "entries_checked": len(entries), "mismatched": mismatched, "missing": missing, "unlisted": unlisted,
              "production_inputs": inputs, "n_slides": sum(v["images"] for v in inputs.values())}
    report["ok"] = not (mismatched or missing or unlisted or any(v["unpaired"] for v in inputs.values()))
    json.dump(report, open(a.report, "w"), indent=1)
    print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in report.items() if k != "production_inputs"}, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
