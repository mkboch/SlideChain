"""Validate the returned evaluation files output1.csv ... output4.csv against the package template. Standard library only.
Never edits a file and never fills a label; it only reports.

Per file (src/slidechain_rev/human_eval.validate_rows): exact file name; participant_id on every row; header; row-ID set identical to
annotations/four_rater_pilot_v1/row_manifest.csv (no missing, unknown or duplicate IDs; reordering is a warning, since rows are matched by
row_id); fixed and content cells unchanged (warning; the template is authoritative); value domains per row type; only the editable columns
of each row type used; Task A slots all-or-nothing and ref_p = other explained; slide-log formats; categories_correct within
categories_proposed (when content is released); completeness per row type and declarations confirmed.
Across files: every file has exactly the same row-ID set (error otherwise); two files with identical Task B/C judgement columns
(>= 50 labels) are reported for the coordinator to review with the participants' declarations (warning, not an error).
Usage:
  python3 -I scripts/validate_human_eval_returns.py DIR_OR_FILES... [--report PATH] [--require-complete] [--require-all-four]
Exit status 0 only if every file is valid (and complete / all four present when required).
"""
import argparse
import csv
import glob
import hashlib
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import human_eval as H  # noqa: E402

TEMPLATE = os.path.join(ROOT, "annotations/four_rater_pilot_v1/row_manifest.csv")
RELEASED = os.path.join(ROOT, "annotations/four_rater_pilot_v1/released")


def load_template(path=TEMPLATE):
    return H.read_csv(path)[1]


def released_content():
    p = os.path.join(RELEASED, "output1.csv")
    if not os.path.isfile(p):
        return None
    return {r["row_id"]: {c: r[c] for c in H.CONTENT + ["content_status"]} for r in H.read_csv(p)[1]}


def label_signature(rows):
    """Hash of the Task B/C judgement columns (the fields that enter agreement)."""
    keep = sorted({c for fs in H.AGREEMENT_FIELDS.values() for c in fs})
    lab = sorted((r.get("row_id", ""), tuple(r.get(c, "").strip() for c in keep)) for r in rows)
    n = sum(1 for _, v in lab for x in v if x)
    return hashlib.sha256(json.dumps(lab).encode()).hexdigest(), n


def validate(paths, template, released=None):
    name_to_pid = {v: k for k, v in H.OUTPUT_NAME.items()}
    files, report = {}, {"files": {}, "cross_file": {}}
    for p in paths:
        base = os.path.basename(p)
        entry = {"path": p, "sha256": hashlib.sha256(open(p, "rb").read()).hexdigest()}
        pid = name_to_pid.get(base)
        if pid is None:
            entry.update({"ok": False, "complete": False, "errors": [{"check": "file_name", "detail": f"expected one of {sorted(name_to_pid)}"}]})
            report["files"][base] = entry
            continue
        try:
            header, rows = H.read_csv(p)
        except (UnicodeDecodeError, csv.Error) as e:
            entry.update({"ok": False, "complete": False, "errors": [{"check": "read", "detail": f"{type(e).__name__}: {e}"[:300]}]})
            report["files"][base] = entry
            continue
        entry["participant_id"] = pid
        entry.update(H.validate_rows(header, rows, template, pid, released))
        files[pid] = rows
        report["files"][base] = entry
    sets = {pid: frozenset(r.get("row_id", "") for r in rows) for pid, rows in files.items()}
    report["cross_file"]["row_id_sets_identical"] = len(set(sets.values())) <= 1
    sigs = {pid: label_signature(rows) for pid, rows in files.items()}
    same = [(a, b) for i, a in enumerate(sorted(sigs)) for b in sorted(sigs)[i + 1:] if sigs[a][0] == sigs[b][0] and sigs[a][1] >= 50]
    report["cross_file"]["identical_label_columns"] = same
    report["cross_file"]["participants_present"] = sorted(files)
    report["ok"] = all(f.get("ok") for f in report["files"].values()) and report["cross_file"]["row_id_sets_identical"]
    report["complete"] = report["ok"] and all(f.get("complete") for f in report["files"].values())
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--report")
    ap.add_argument("--require-complete", action="store_true")
    ap.add_argument("--require-all-four", action="store_true")
    ap.add_argument("--template", default=TEMPLATE)
    a = ap.parse_args()
    paths = []
    for x in a.inputs:
        paths += sorted(glob.glob(os.path.join(x, "output*.csv"))) if os.path.isdir(x) else [x]
    if not paths:
        sys.exit("no output*.csv found")
    rep = validate(paths, load_template(a.template), released_content())
    rep["generated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rep["template_sha256"] = hashlib.sha256(open(a.template, "rb").read()).hexdigest()
    all_four = rep["cross_file"]["participants_present"] == H.PARTICIPANTS
    rep["all_four_present"] = all_four
    if a.report:
        json.dump(rep, open(a.report, "w"), indent=1)
    for base, f in rep["files"].items():
        comp = " ".join(f"{k}={v['complete']}/{v['total']}" for k, v in f.get("completion", {}).items())
        print(f"{base}: ok={f.get('ok')} complete={f.get('complete')} errors={len(f.get('errors', []))} warnings={len(f.get('warnings', []))} {comp}")
        for e in f.get("errors", []):
            print("  ERROR", json.dumps(e)[:400])
        for w in f.get("warnings", []):
            print("  warning", json.dumps(w)[:300])
    if rep["cross_file"]["identical_label_columns"]:
        print("  warning: identical Task B/C judgements in", rep["cross_file"]["identical_label_columns"], "- coordinator review required")
    print(f"cross-file: row IDs identical={rep['cross_file']['row_id_sets_identical']} identical label columns={rep['cross_file']['identical_label_columns']} "
          f"participants={rep['cross_file']['participants_present']}")
    ok = rep["ok"] and (rep["complete"] or not a.require_complete) and (all_four or not a.require_all_four)
    print("RESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
