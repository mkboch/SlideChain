"""Phase C: dataset-level completeness/integrity audit and data freeze over ALL model-task records (production + qualified L18).

Independent of the per-unit production checks: every record is re-derived from the source files, the frozen config and the frozen parser.
Per record:
  identity     file name == job == L{lec}_S{slide}_{task}; directory == model; model and revision == frozen config; one record per key
  protocol     max_new_tokens, prompt_spec_sha256, runner_version, parser_version == frozen config
  inputs       image_sha256 / transcript_sha256 == source manifest (data_manifests/original_sha256.tsv)
  generation   generated_ids_sha256 and answer_sha256 recomputed; generated_token_count == len(ids) <= max_new_tokens;
               stop_reason consistent with generation_status (eos <-> last id in eos_token_ids; length <-> count == max_new_tokens)
  parse        frozen parser re-run on (answer_text, task, source transcript, hit_token_limit) == stored parse, byte-for-byte as JSON
  failures     generation_error records carry error_class and no parse; failures are never eligible (never an empty set)
Completeness: expected = every Slide image in the source tree for each lecture x 4 models x 2 tasks; missing and extra keys listed.
Ledger: scripts/audit_ledger.py is run on every run directory.
Writes <out>/dataset_audit.json, <out>/failure_audit.csv (model x task x outcome, with denominators), <out>/failure_audit_by_lecture.csv,
<out>/analysis_input_manifest.tsv (sha256, bytes, relpath of every record and ledger) and its SHA-256.
Usage: python3 -I scripts/audit_dataset.py --runs results/runs/qual_L18_v1_1 results/runs/prod_v2/L* --out results/production/freeze_v1
       [--partial]  (allow missing keys, for checks while production runs; never used for the freeze)
"""
import argparse
import collections
import csv
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.parser_v2 import PARSER_VERSION, parse_answer  # noqa: E402
from slidechain_rev.production_checks import canonical_digest  # noqa: E402

SOURCE_ROOT = "/scratch/manikm"
TASKS = ("concepts", "triples")
OUTCOMES = ["ok_nonempty", "ok_empty", "truncated", "invalid_json", "schema_invalid", "empty_answer", "harness_error"]
ELIGIBLE = {"ok_nonempty", "ok_empty"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def outcome(r):
    return "harness_error" if r.get("generation_status") == "generation_error" else (r.get("parse") or {}).get("status")


def load_manifest():
    m = {}
    with open(os.path.join(ROOT, "data_manifests/original_sha256.tsv")) as f:
        for line in f:
            if line.startswith("#") or line.startswith("sha256\t"):
                continue
            h, _, _, rel = line.rstrip("\n").split("\t", 3)
            m[rel] = h
    return m


def expected_keys(lectures, models):
    keys = set()
    for lec in lectures:
        d = os.path.join(SOURCE_ROOT, f"Lecture {lec}", "Images")
        for f in os.listdir(d):
            mm = re.match(r"^Slide(\d+)\.jpe?g$", f, re.I)
            if mm:
                keys.update((lec, int(mm.group(1)), m, t) for m in models for t in TASKS)
    return keys


def check_record(path, r, cfg, prompt_sha, man, transcripts):
    p = []
    lec, slide, task, model = r.get("lecture"), r.get("slide"), r.get("task"), r.get("model")
    job = f"L{lec}_S{slide}_{task}"
    if os.path.basename(path) != job + ".json" or r.get("job") != job:
        p.append("identity: file/job mismatch")
    if model not in cfg["models"] or os.path.basename(os.path.dirname(path)) != model.replace("/", "__"):
        p.append("identity: model/directory mismatch")
    elif r.get("revision") != cfg["models"][model]["revision"]:
        p.append("protocol: revision != frozen")
    if task not in TASKS:
        p.append("identity: unknown task")
    mnt = cfg["decoding"]["max_new_tokens"]
    if r.get("max_new_tokens") != mnt:
        p.append("protocol: max_new_tokens")
    if r.get("prompt_spec_sha256") != prompt_sha:
        p.append("protocol: prompt_spec_sha256")
    if r.get("runner_version") != cfg["runner_version"]:
        p.append("protocol: runner_version")
    img_rel, txt_rel = f"Lecture {lec}/Images/Slide{slide}.JPG", f"Lecture {lec}/Texts/Slide{slide}.txt"
    if man.get(img_rel) != r.get("image_sha256"):
        p.append("inputs: image_sha256 != source manifest")
    if man.get(txt_rel) != r.get("transcript_sha256"):
        p.append("inputs: transcript_sha256 != source manifest")
    gs = r.get("generation_status")
    if gs == "generation_error":
        if not r.get("error_class"):
            p.append("failure: generation_error without error_class")
        if r.get("parse"):
            p.append("failure: generation_error carries a parse")
        return p
    if gs not in ("completed_eos", "hit_token_limit"):
        p.append(f"generation: unexpected status {gs}")
    ids = r.get("generated_ids") or []
    if sha(json.dumps(ids).encode()) != r.get("generated_ids_sha256"):
        p.append("generation: generated_ids_sha256")
    if r.get("generated_token_count") != len(ids) or len(ids) > mnt:
        p.append("generation: token count")
    ans = r.get("answer_text")
    if not isinstance(ans, str) or sha(ans.encode()) != r.get("answer_sha256"):
        p.append("generation: answer_sha256")
    eos = set(r.get("eos_token_ids") or [])
    stop = r.get("stop_reason")
    if gs == "completed_eos" and not (stop == "eos" and ids and ids[-1] in eos):
        p.append("generation: completed_eos without terminal eos")
    if gs == "hit_token_limit" and not (stop == "length" and len(ids) == mnt and not (eos & set(ids))):
        p.append("generation: hit_token_limit inconsistent")
    if txt_rel not in transcripts:
        transcripts[txt_rel] = open(os.path.join(SOURCE_ROOT, txt_rel), encoding="utf-8").read().strip()
    reparsed = parse_answer(ans, task, transcripts[txt_rel], hit_token_limit=(stop == "length"))
    if json.dumps(reparsed, sort_keys=True) != json.dumps(r.get("parse"), sort_keys=True):
        p.append("parse: frozen parser re-run differs from stored parse")
    if (r.get("parse") or {}).get("parser_version") != PARSER_VERSION or PARSER_VERSION != cfg["parser_version"]:
        p.append("protocol: parser_version")
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args()
    cfg = json.load(open(os.path.join(ROOT, "configs/production_v2.json")))
    digest = canonical_digest(cfg)
    frozen = open(os.path.join(ROOT, "configs/production_v2.json.sha256")).read().split()[0]
    prompt_sha = cfg["code_sha256"][cfg["prompt_spec"]]
    man = load_manifest()
    models = sorted(cfg["models"])
    lectures = sorted(set(cfg["production_lectures"]) | {cfg["qualification"]["lecture"]})

    recs, dup, problems, files = {}, [], collections.defaultdict(list), []
    transcripts = {}
    for run in a.runs:
        for path in sorted(glob.glob(os.path.join(run, "generations", "*", "*.json"))):
            raw = open(path, "rb").read()
            files.append((sha(raw), len(raw), os.path.relpath(path, ROOT)))
            r = json.loads(raw)
            k = (r.get("lecture"), r.get("slide"), r.get("model"), r.get("task"))
            if k in recs:
                dup.append(os.path.relpath(path, ROOT))
                continue
            recs[k] = r
            for msg in check_record(path, r, cfg, prompt_sha, man, transcripts):
                problems[msg].append(os.path.relpath(path, ROOT))
        for lp in sorted(glob.glob(os.path.join(run, "ledger", "*.jsonl"))):
            raw = open(lp, "rb").read()
            files.append((sha(raw), len(raw), os.path.relpath(lp, ROOT)))
    exp = expected_keys(lectures, models)
    missing, extra = sorted(exp - set(recs)), sorted(set(recs) - exp)

    ledgers = {}
    for run in a.runs:
        res = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts/audit_ledger.py"), run], capture_output=True, text=True)
        ledgers[os.path.relpath(run, ROOT)] = res.returncode

    # failure audit with explicit denominators
    os.makedirs(a.out, exist_ok=True)
    tab = collections.defaultdict(collections.Counter)
    bylec = collections.defaultdict(collections.Counter)
    elig_zero_valid = collections.Counter()
    attempts_gt1 = collections.Counter()
    for (lec, s, m, t), r in recs.items():
        o = outcome(r)
        tab[(m, t)][o] += 1
        tab[(m, t)]["hit_token_limit"] += r.get("generation_status") == "hit_token_limit"
        bylec[(lec, m, t)][o] += 1
        if o in ELIGIBLE and not (r.get("parse") or {}).get("n_items_schema_valid"):
            elig_zero_valid[(m, t)] += 1
        attempts_gt1[(m, t)] += (r.get("attempt_number") or 1) > 1
    rows = []
    for m in models:
        for t in TASKS:
            c = tab[(m, t)]
            n = sum(c[o] for o in OUTCOMES)
            row = {"model": m, "task": t, "n_records": n, "n_expected": sum(1 for k in exp if k[2] == m and k[3] == t)}
            row.update({o: c[o] for o in OUTCOMES})
            row.update({"eligible": c["ok_nonempty"] + c["ok_empty"], "failed": n - c["ok_nonempty"] - c["ok_empty"],
                        "failure_rate": round((n - c["ok_nonempty"] - c["ok_empty"]) / n, 6) if n else None,
                        "hit_token_limit": c["hit_token_limit"], "eligible_with_zero_schema_valid_items": elig_zero_valid[(m, t)],
                        "records_attempt_gt1": attempts_gt1[(m, t)]})
            rows.append(row)
    with open(os.path.join(a.out, "failure_audit.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(a.out, "failure_audit_by_lecture.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lecture", "model", "task", "n_records", *OUTCOMES])
        for (lec, m, t) in sorted(bylec):
            c = bylec[(lec, m, t)]
            w.writerow([lec, m, t, sum(c.values()), *(c[o] for o in OUTCOMES)])
    files.sort(key=lambda x: x[2])
    mpath = os.path.join(a.out, "analysis_input_manifest.tsv")
    with open(mpath, "w") as f:
        f.write("sha256\tbytes\trelpath\n")
        f.writelines(f"{h}\t{b}\t{p}\n" for h, b, p in files)
    msha = sha(open(mpath, "rb").read())
    open(mpath + ".sha256", "w").write(f"{msha}  analysis_input_manifest.tsv\n")

    ok = (not problems and not dup and not extra and all(v == 0 for v in ledgers.values()) and digest == frozen
          and (a.partial or not missing))
    rep = {"ok": ok, "partial": a.partial, "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "script_sha256": sha(open(__file__, "rb").read()), "config_digest": digest, "config_digest_matches_frozen": digest == frozen,
           "runs": [os.path.relpath(r, ROOT) for r in a.runs], "lectures_expected": lectures,
           "n_expected": len(exp), "n_records": len(recs), "n_missing": len(missing), "n_extra": len(extra), "n_duplicates": len(dup),
           "n_missing_by_lecture": {str(l): n for l, n in sorted(collections.Counter(k[0] for k in missing).items())},
           "missing_first50": [list(k) for k in missing[:50]], "extra": [list(k) for k in extra], "duplicates": dup,
           "n_record_files": sum(1 for x in files if "/generations/" in x[2]), "problems": {k: {"n": len(v), "first10": v[:10]} for k, v in problems.items()},
           "ledger_audit_rc": ledgers, "analysis_input_manifest_sha256": msha,
           "outcomes_total": dict(sum((tab[k] for k in tab), collections.Counter()))}
    json.dump(rep, open(os.path.join(a.out, "dataset_audit.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in rep.items() if k not in ("missing_first50", "extra", "duplicates")}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
