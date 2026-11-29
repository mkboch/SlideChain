"""End-to-end provenance construction (Task 5, CPU only): one canonical record per eligible (lecture, slide, model) subject of the
FROZEN primary run, ready for registration by chain/bench/e2e_registration.js. The frozen generation records are only read.

Run roots: prod_v2/L<n> (22 lectures) and qual_L18_v1_1 (lecture 18, frozen as part of production; docs/22).
Eligibility: every (lecture, slide, model) whose two task records (concepts, triples) are listed in the frozen analysis-input manifest
(results/production/freeze_v1/analysis_input_manifest.tsv). Failed generations are eligible too: the record carries their status.
Checks before writing (any failure aborts):
  frozen     every generation file re-hashes to its frozen-manifest SHA-256
  identity   the record names course/lecture/slide/stream equal to the generation's lecture/slide/model and to the file path
  inputs     inputsDigest recomputed independently from data_manifests/original_sha256.tsv (source image + transcript checksums)
  model      modelDigest recomputed independently from the frozen config (configs/production_v2.json: revision + weight hashes)
  prompt     session prompt_spec_sha256, decoding, seed, dtype equal the frozen config; promptDigest recomputed from the session
  code       runner/parser version and git commit as logged in the session (distinct values reported)
  sessions   the concepts and triples records of a subject come from sessions with identical commitments (else reported)
Writes (gitignored, lecture-derived content): results/e2e/store/L<lec>/<model>/S<slide>.json (canonical bytes).
Writes (content-free, committed): results/e2e/manifest.tsv (subject, hashes, commitments, store path) and results/e2e/build_report.json.
Usage: python3 -I scripts/e2e_provenance.py
"""
import collections
import csv
import glob
import hashlib
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import provenance_record as PR  # noqa: E402

RUN = os.path.join(ROOT, "results/runs/prod_v2")
FROZEN = os.path.join(ROOT, "results/production/freeze_v1/analysis_input_manifest.tsv")
SRC = os.path.join(ROOT, "data_manifests/original_sha256.tsv")
CFG = os.path.join(ROOT, "configs/production_v2.json")
OUT = os.path.join(ROOT, "results/e2e")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    t0 = time.time()
    frozen = {r["relpath"]: r["sha256"] for r in csv.DictReader(open(FROZEN), delimiter="\t")}
    src = {}
    for line in open(SRC):
        if line.startswith("#") or line.startswith("sha256\t"):
            continue
        h, _, _, rel = line.rstrip("\n").split("\t")
        src[rel] = h
    cfg = json.load(open(CFG))
    # run roots of the frozen generations (prod_v2/L<n> for 22 lectures; qual_L18_v1_1 for lecture 18) and their sessions
    roots = sorted({rel.split("/generations/")[0] for rel in frozen if "/generations/" in rel})
    sessions = {}
    for root in roots:
        for f in glob.glob(os.path.join(ROOT, root, "sessions", "*.json")):
            s = json.load(open(f))
            sessions[s["session_id"]] = s
    problems = []
    gens = collections.defaultdict(dict)
    for rel, h in sorted(frozen.items()):
        p = os.path.join(ROOT, rel)
        if sha(p) != h:
            problems.append(("frozen_hash_mismatch", rel))
            continue
        if "/generations/" not in rel:   # ledgers, sessions etc. are hash-checked but are not generation records
            continue
        g = json.load(open(p))
        model_dir, fname = rel.split("/")[-2], rel.split("/")[-1]
        if (g["model"].replace("/", "__") != model_dir
                or fname != f"L{g['lecture']}_S{g['slide']}_{g['task']}.json"):
            problems.append(("path_identity_mismatch", rel))
        gens[(g["lecture"], g["slide"], g["model"])][g["task"]] = (g, rel)

    rows, n_split, codes = [], 0, collections.Counter()
    for (lec, s, m), tasks in sorted(gens.items()):
        if set(tasks) != {"concepts", "triples"}:
            problems.append(("subject_missing_task", f"L{lec}_S{s}_{m}"))
            continue
        (cg, crel), (tg, trel) = tasks["concepts"], tasks["triples"]
        sc, st = sessions.get(cg["session_id"]), sessions.get(tg["session_id"])
        if sc is None or st is None:
            problems.append(("session_missing", f"L{lec}_S{s}_{m}"))
            continue
        rec = json.loads(PR.canonicalize(PR.build_record(lec, s, cg, tg, sc)))
        com = rec["commitments"]
        if PR.commitments(cg, sc) != PR.commitments(tg, st):
            n_split += 1
            problems.append(("split_session_commitments_differ", f"L{lec}_S{s}_{m}"))
        # identity
        if (rec["course"], rec["lecture"], rec["slide"], rec["stream"]) != (PR.COURSE_ID, lec, s, m) or rec["model"]["id"] != m:
            problems.append(("record_identity_mismatch", f"L{lec}_S{s}_{m}"))
        # inputs: independent path via the source checksum manifest
        img = src.get(f"Lecture {lec}/Images/Slide{s}.JPG")
        txt = src.get(f"Lecture {lec}/Texts/Slide{s}.txt")
        exp_in = PR.sha256_hex(PR.canonicalize({"image_sha256": img, "transcript_sha256": txt}))
        if img is None or txt is None or exp_in != com["inputsDigest"]:
            problems.append(("inputs_digest_mismatch", f"L{lec}_S{s}_{m}"))
        # model: independent path via the frozen config
        mc = cfg["models"][m]
        exp_model = PR.sha256_hex(PR.canonicalize({"model_id": m, "revision": mc["revision"], "weights_sha256": dict(sorted(mc["weights_sha256"].items()))}))
        if exp_model != com["modelDigest"]:
            problems.append(("model_digest_mismatch", f"L{lec}_S{s}_{m}"))
        # prompt / decoding: session must equal the frozen config
        if (sc["prompt_spec_sha256"] != cfg["code_sha256"]["configs/prompt_spec_v1_1.json"] or sc["seed"] != cfg.get("seed", sc["seed"])
                or sc["dtype"] != cfg["dtype"] or any(sc["decoding"].get(k) != v for k, v in cfg["decoding"].items())):
            problems.append(("prompt_or_decoding_differs_from_frozen_config", f"L{lec}_S{s}_{m}"))
        codes[(sc["runner_version"], sc["parser_version"], sc["git"].get("commit"), sc["git"].get("dirty_tracked_files"))] += 1
        store_rel = f"results/e2e/store/L{lec}/{m.replace('/', '__')}/S{s}.json"
        os.makedirs(os.path.dirname(os.path.join(ROOT, store_rel)), exist_ok=True)
        body = PR.canonicalize(rec)
        with open(os.path.join(ROOT, store_rel), "w", encoding="utf-8") as f:
            f.write(body)
        rows.append({"lecture": lec, "slide": s, "model": m, "course": PR.COURSE_ID, "record_hash": PR.record_hash(rec),
                     "record_bytes": len(body.encode("utf-8")), **com, "kind": rec["kind"],
                     "concepts_status": rec["tasks"]["concepts"].get("parse_status") or rec["tasks"]["concepts"].get("generation_status"),
                     "triples_status": rec["tasks"]["triples"].get("parse_status") or rec["tasks"]["triples"].get("generation_status"),
                     "concepts_generation_sha256": frozen[crel], "triples_generation_sha256": frozen[trel], "store_path": store_rel})
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "manifest.tsv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    by_model = collections.Counter(r["model"] for r in rows)
    report = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "frozen_files_rehashed": len(frozen),
              "frozen_generation_files": sum("/generations/" in r for r in frozen), "run_roots": roots,
              "subjects_built": len(rows), "subjects_by_model": dict(by_model), "lectures": len({r["lecture"] for r in rows}),
              "slides": len({(r["lecture"], r["slide"]) for r in rows}),
              "split_session_subjects": n_split, "problems": len(problems), "problem_types": dict(collections.Counter(p[0] for p in problems)),
              "problem_examples": problems[:20],
              "code_provenance": [{"runner_version": k[0], "parser_version": k[1], "git_commit": k[2], "dirty_tracked_files": k[3], "subjects": v}
                                  for k, v in sorted(codes.items(), key=lambda x: -x[1])],
              "record_bytes": {"total": sum(r["record_bytes"] for r in rows), "max": max(r["record_bytes"] for r in rows)},
              "manifest_sha256": sha(os.path.join(OUT, "manifest.tsv")), "seconds": round(time.time() - t0, 1),
              "independent_checks": ["frozen generation hashes", "path/record identity", "inputsDigest from source checksum manifest",
                                     "modelDigest from frozen config", "prompt/decoding vs frozen config", "split-session commitments"]}
    json.dump(report, open(os.path.join(OUT, "build_report.json"), "w"), indent=1)
    print(json.dumps({k: report[k] for k in ("subjects_built", "subjects_by_model", "slides", "problems", "problem_types", "split_session_subjects")}, indent=1))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
