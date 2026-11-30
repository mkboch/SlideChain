"""Section VI (c): versioned provenance records for the modality ablation (retrospective, isolated test registry only).

Prespecified subset (fixed before any trace was computed): ALL 161 slides x 3 models of the pre-registered modality study
(annotations/sampling_manifest_FINAL.csv role == analysis; configs/modality_ablation_v1.json), i.e. 483 subjects, each with four
versions in a FIXED registration order: M_combined (Initial) -> M_image_only -> M_transcript_only -> M_blank_image (Revision).
The order is a registration order for the test registry only; it does not claim that one condition superseded another, and the
records state that they were registered retrospectively (outputs generated 2026-10-31).

Two record variants are built from the SAME raw generation records:
  current   : src/slidechain_rev/provenance_record.build_record (the builder used for the 9,102-version history) + a derivation
              block naming the condition, exactly as the B2_low Revisions were built (scripts/build_version_histories.py).
              On-chain commitments = provenance_record.commitments() unchanged.
  extended  : identical records, but inputsDigest is replaced by the PROPOSED condition-aware effective-input commitment
              (src/slidechain_rev/effective_input.py) binding what the model actually received: image mode + effective image
              hash (original / blank-pixel hash / none), image tokens, whether the transcript was in the prompt + its hash, and
              the prompt spec. A proposed extension, not the protocol of the registered history.
Inputs, relative to SLIDECHAIN_ROOT (restricted, not distributed): annotations/sampling_manifest_FINAL.csv and
results/runs/modality_v1/<condition>/annotation161/{generations,sessions}.
Outputs (private: the records embed model outputs): $SLIDECHAIN_WORK/section6/modality_store/<variant>/... and
$SLIDECHAIN_WORK/section6/modality_manifest_<variant>.tsv, whose store_path is relative to $SLIDECHAIN_WORK/section6.
Run: python scripts/section6/s6_build_modality_records.py
"""
from __future__ import annotations

import csv
import glob
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("SLIDECHAIN_ROOT", REPO))
WORK = Path(os.environ.get("SLIDECHAIN_WORK", REPO / "work" / "recalc")) / "section6"
sys.path.insert(0, str(REPO / "src"))
from slidechain_rev import provenance_record as PR  # noqa: E402
from slidechain_rev.effective_input import effective_inputs_digest as extended_inputs  # noqa: E402

CONDS = ["M_combined", "M_image_only", "M_transcript_only", "M_blank_image"]
MODELS = ["Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
REGISTERED_UTC = "2026-11-29 (retrospective, isolated local test registry)"


def main():
    man = {(int(r["lecture"]), int(r["slide"])) for r in csv.DictReader(open(ROOT / "annotations/sampling_manifest_FINAL.csv")) if r["role"] == "analysis"}
    assert len(man) == 161
    sessions = {}
    for c in CONDS:
        for p in glob.glob(str(ROOT / f"results/runs/modality_v1/{c}/annotation161/sessions/*.json")):
            s = json.loads(Path(p).read_text())
            sessions[s["session_id"]] = s
    rows = {"current": [], "extended": []}
    for (L, S) in sorted(man):
        for m in MODELS:
            md = m.replace("/", "__")
            for vi, c in enumerate(CONDS, 1):
                gens = {t: json.loads((ROOT / f"results/runs/modality_v1/{c}/annotation161/generations/{md}/L{L}_S{S}_{t}.json").read_text())
                        for t in ("concepts", "triples")}
                assert all(g["modality_condition"] == c for g in gens.values())
                sc = sessions[gens["concepts"]["session_id"]]
                assert PR.commitments(gens["concepts"], sc) == PR.commitments(gens["triples"], sessions[gens["triples"]["session_id"]])
                base = json.loads(PR.canonicalize(PR.build_record(L, S, gens["concepts"], gens["triples"], sc, kind="Initial" if vi == 1 else "Revision")))
                g = gens["concepts"]
                base["derivation"] = {"type": "modality_condition_generation", "experiment": "modality_ablation_v1 (pre-registered)",
                                      "condition": c, "image_input": g.get("image_input"), "transcript_input": g.get("transcript_input"),
                                      "prompt_spec_sha256": g["prompt_spec_sha256"], "blank_image_pixels_sha256": g.get("blank_image_pixels_sha256"),
                                      "generated_utc": g.get("finished_utc"), "registered": REGISTERED_UTC,
                                      "statement": "Alternative input-condition generation of the same slide and model; the version order is a registration order, not a supersession."}
                for variant in ("current", "extended"):
                    rec = json.loads(json.dumps(base))
                    if variant == "extended":
                        rec["commitments"]["inputsDigest"] = extended_inputs(g)
                        assert extended_inputs(gens["triples"]) == rec["commitments"]["inputsDigest"]
                    rel = WORK / f"modality_store/{variant}/L{L}/{md}/S{S}_v{vi}_{c}.json"
                    rel.parent.mkdir(parents=True, exist_ok=True)
                    b = PR.canonicalize(rec).encode()
                    rel.write_bytes(b)
                    rows[variant].append({"lecture": L, "slide": S, "model": m, "version": vi, "kind": rec["kind"], "parent_version": vi - 1,
                                          "record_hash": PR.record_hash(rec), **rec["commitments"], "record_bytes": len(b), "store_path": str(rel.relative_to(WORK)),
                                          "source": f"modality_v1/{c} (real generation, registered retrospectively)", "condition": c})
    for variant, rs in rows.items():
        rs.sort(key=lambda r: (r["version"], r["lecture"], r["slide"], r["model"]))
        with open(WORK / f"modality_manifest_{variant}.tsv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rs[0]), delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(rs)
        print(variant, len(rs), "versions", len({(r['lecture'], r['slide'], r['model']) for r in rs}), "subjects")


if __name__ == "__main__":
    main()
