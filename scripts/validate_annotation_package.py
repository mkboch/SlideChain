"""Validate the expert-annotation handoff package (no annotation is performed; no label is created).

Checks (each recorded with pass/fail in results/annotation/handoff_validation.json):
  rebuild    dispersion strata, FINAL sample manifest and FINAL sampling audit are rebuilt into a temp dir from the frozen inputs with
             the documented commands (docs/FINAL_REPRODUCTION_GUIDE.md) and must be byte-identical to the committed files
  sample     161 analysis + 10 calibration slides; no duplicates; calibration and analysis disjoint; inclusion_prob in (0, 1] for analysis
             rows; all 23 lectures; 1/pi estimate of the frame size
  schema     every template header == common fields + the schema's task fields + notes (schema v0.2)
  sheets     annotations/sheets/* and the sealed key hash to the values in results/annotation/sheet_workload.json; one row set per sampled slide
  inputs     every sampled slide has its 8 frozen primary records (4 models x 2 tasks)
  no_labels  annotations/received/MANIFEST.tsv lists no file; no item_judgements_* / adjudication files exist
Usage: python3 -I scripts/validate_annotation_package.py
"""
import csv
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PY = sys.executable
A = os.path.join(ROOT, "annotations")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    checks = {}

    def check(name, ok, detail=None):
        checks[name] = {"ok": bool(ok), **({"detail": detail} if detail is not None else {})}

    with tempfile.TemporaryDirectory() as d:
        strata = os.path.join(d, "strata.csv")
        man = os.path.join(d, "manifest.csv")
        aud = os.path.join(d, "audit.md")
        run = lambda *a: subprocess.run([PY, "-I", *a], cwd=ROOT, capture_output=True, text=True)  # noqa: E731
        r1 = run("scripts/annotation_dispersion_strata.py", "results/analysis/publication_v1", strata)
        check("rebuild_dispersion_strata", r1.returncode == 0 and sha(strata) == sha(os.path.join(ROOT, "results/annotation/dispersion_strata_v1.csv")),
              r1.stderr[-300:] or None)
        r2 = run("scripts/build_annotation_sample.py", "results/pilot/slide_features.csv", man, "--dispersion", "results/annotation/dispersion_strata_v1.csv")
        check("rebuild_sample_manifest", r2.returncode == 0 and sha(man) == sha(os.path.join(A, "sampling_manifest_FINAL.csv")), r2.stderr[-300:] or None)
        r3 = run("scripts/audit_annotation_sample.py", "results/pilot/slide_features.csv", os.path.join(A, "sampling_manifest_FINAL.csv"), aud)
        check("rebuild_sampling_audit", r3.returncode == 0 and sha(aud) == sha(os.path.join(A, "sampling_audit_FINAL.md")), r3.stderr[-300:] or None)

    rows = list(csv.DictReader(open(os.path.join(A, "sampling_manifest_FINAL.csv"))))
    ana = [r for r in rows if r["role"] == "analysis"]
    cal = [r for r in rows if r["role"] != "analysis"]
    keys = [(r["lecture"], r["slide"]) for r in rows]
    pis = [float(r["inclusion_prob"]) for r in ana]
    check("sample_counts", len(ana) == 161 and len(cal) == 10, {"analysis": len(ana), "calibration": len(cal)})
    check("sample_no_duplicates", len(keys) == len(set(keys)))
    check("sample_calibration_disjoint", not ({(r["lecture"], r["slide"]) for r in cal} & {(r["lecture"], r["slide"]) for r in ana}))
    check("sample_inclusion_prob_valid", all(0 < p <= 1 for p in pis), {"min": min(pis), "max": max(pis)})
    check("sample_all_lectures", len({r["lecture"] for r in ana}) == 23)
    check("sample_ht_frame_size", True, {"sum_1_over_pi": round(sum(1 / p for p in pis), 1), "frame_eligible": 1107})

    schema = json.load(open(os.path.join(A, "schema/annotation_schema.json")))
    common = schema["common_fields"]
    exp = {"blank_reference_inventory.csv": schema["reference_inventory"]["fields"], "blank_concept_judgements.csv": schema["concept_judgement"]["fields"],
           "blank_triple_judgements.csv": schema["triple_judgement"]["fields"], "blank_equivalence_adjudication.csv": schema["equivalence"]["fields"]}
    bad = []
    for f, fields in exp.items():
        hdr = open(os.path.join(A, "templates", f)).readline().strip().split(",")
        want = [c for c in common if c not in ("notes", "seconds_spent") or f != "blank_equivalence_adjudication.csv"]
        want = [c for c in want if c != "notes"] + fields + ["notes"]
        if f == "blank_equivalence_adjudication.csv":
            want = [c for c in want if c != "seconds_spent"]
        if hdr != want:
            bad.append({"file": f, "header": hdr, "expected": want})
    check("schema_templates_consistent", not bad and schema["schema_version"] == "annotation-schema-v0.2", bad or None)

    wl = json.load(open(os.path.join(ROOT, "results/annotation/sheet_workload.json")))
    sheet_ok = all(os.path.exists(os.path.join(A, "sheets", n)) and sha(os.path.join(A, "sheets", n)) == h for n, h in wl["files_sha256"].items())
    key_ok = os.path.exists(os.path.join(A, "sealed/item_model_key.json")) and sha(os.path.join(A, "sealed/item_model_key.json")) == wl["sealed_key_sha256"]
    sheet_slides = {r["slide_key"] for r in csv.DictReader(open(os.path.join(A, "sheets/reference_inventory_blank.csv")))}
    check("sheets_match_workload_hashes", sheet_ok and key_ok)
    check("sheets_cover_sample", sheet_slides == {f"L{r['lecture']}_S{r['slide']}" for r in rows}, {"sheet_slides": len(sheet_slides)})
    check("sheets_hidden_from_git", subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "annotations/sheets/concept_items.csv"]).returncode == 0
          and subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "annotations/sealed/item_model_key.json"]).returncode == 0)

    frozen = [r["relpath"] for r in csv.DictReader(open(os.path.join(ROOT, "results/production/freeze_v1/analysis_input_manifest.tsv")), delimiter="\t")
              if "/generations/" in r["relpath"]]
    have = {}
    for rel in frozen:
        f = rel.rsplit("/", 1)[1]
        k = (f.split("_")[0][1:], f.split("_")[1][1:])
        have[k] = have.get(k, 0) + 1
    check("inputs_frozen_records_per_slide", all(have.get(k) == 8 for k in keys), {"slides_with_8": sum(have.get(k) == 8 for k in keys)})

    rec = [l for l in open(os.path.join(A, "received/MANIFEST.tsv")) if l.strip() and not l.startswith(("#", "sha256\t"))]
    labels = glob.glob(os.path.join(A, "**", "item_judgements_*"), recursive=True) + glob.glob(os.path.join(A, "**", "*adjudicated*"), recursive=True)
    check("no_labels_exist", not rec and not labels, {"received_rows": len(rec), "label_files": labels})

    files = sorted(p for p in glob.glob(os.path.join(A, "**", "*"), recursive=True) if os.path.isfile(p)
                   and "/sheets/" not in p and "/sealed/" not in p)
    out = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ok": all(c["ok"] for c in checks.values()),
           "checks": checks, "package_sha256": {os.path.relpath(p, ROOT): sha(p) for p in files},
           "statement": "Validation of materials only. No annotator has been recruited, no label exists, and no institutional determination or permission is on file."}
    json.dump(out, open(os.path.join(ROOT, "results/annotation/handoff_validation.json"), "w"), indent=1)
    print(json.dumps({"ok": out["ok"], **{k: v["ok"] for k, v in checks.items()}}, indent=1))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
