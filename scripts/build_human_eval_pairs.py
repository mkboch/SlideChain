"""Task C candidate equivalence pairs for the four-participant pilot, as declared in configs/human_eval_four_rater_pilot_v1.json. CPU only.

For each of the 48 pilot slides and each task, every unordered pair of distinct pooled items (annotations/sheets/*, model-blind) is scored
by the predeclared proposers (lexical M1/M2 and the pinned all-mpnet-base-v2 rules at tau 0.85). Proposed pairs (any proposer) and control
pairs (no proposer) are sampled per slide x task x stratum (SRSWOR, seed 20261102) with recorded inclusion probabilities. Pairs are shuffled
and the item order inside each pair is randomised, so neither the proposer nor the stratum can be read from position.
Writes:
  annotations/four_rater_pilot_v1/pair_manifest.csv   pair_id, slide_key, task, item_a_id, item_b_id (content-free; committed)
  annotations/sealed/pair_source_key_v1.json          pair_id -> stratum, proposers, similarities, N, n, pi (SEALED; gitignored)
  results/human_eval/four_rater_pilot_v1/pair_design.json   counts per stratum, hashes, provenance (content-free; committed)
Usage:
  python  # environment of requirements/embedding.txt -I scripts/build_human_eval_pairs.py
"""
import collections
import csv
import hashlib
import importlib.metadata as md
import itertools
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import embedding_matching_sensitivity as ES  # noqa: E402  (predeclared rules and the pinned Embedder)

ROOT = ES.ROOT
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.metrics import char_ngram_similarity, norm, norm_predicate  # noqa: E402

CFG = json.load(open(os.path.join(ROOT, "configs/human_eval_four_rater_pilot_v1.json")))
LEX = json.load(open(os.path.join(ROOT, "configs/lexical_matching_sensitivity_v1.json")))
STOP = frozenset(LEX["stopwords"])
TAU, DICE = 0.85, LEX["thresholds_fixed"]["M2_dice"]
CAP_PROPOSED, N_CONTROL = 10, 2
SEED = CFG["task_c_pairs"]["seed"]
OUT_DIR = os.path.join(ROOT, "annotations/four_rater_pilot_v1")
SEALED = os.path.join(ROOT, "annotations/sealed/pair_source_key_v1.json")
DESIGN = os.path.join(ROOT, "results/human_eval/four_rater_pilot_v1/pair_design.json")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def m1(text):
    """M1 token-normalised key (configs/lexical_matching_sensitivity_v1.json)."""
    toks = [t for t in text.split() if t not in STOP]
    return " ".join(sorted(t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t for t in toks))


def load_items():
    wl = json.load(open(os.path.join(ROOT, "results/annotation/sheet_workload.json")))
    for n in ("concept_items.csv", "triple_items.csv"):
        if sha(os.path.join(ROOT, "annotations/sheets", n)) != wl["files_sha256"][n]:
            sys.exit(f"sheet changed since it was built: {n}")
    pilot = [f"L{r['lecture']}_S{r['slide']}" for r in csv.DictReader(open(os.path.join(ROOT, CFG["sample"]["manifest"])))]
    items = {(sk, t): [] for sk in pilot for t in ("concepts", "triples")}
    for r in csv.DictReader(open(os.path.join(ROOT, "annotations/sheets/concept_items.csv"), encoding="utf-8")):
        if (r["slide_key"], "concepts") in items:
            items[(r["slide_key"], "concepts")].append((r["item_id"], norm(r["item"])))
    for r in csv.DictReader(open(os.path.join(ROOT, "annotations/sheets/triple_items.csv"), encoding="utf-8")):
        if (r["slide_key"], "triples") in items:
            items[(r["slide_key"], "triples")].append((r["item_id"], (norm(r["s"]), norm_predicate(r["p"]), norm(r["o"]))))
    return pilot, items, wl


def score(E, task, a, b):
    """Proposers that admit the pair, and the similarities they used."""
    if task == "concepts":
        sim = {"dice": char_ngram_similarity(a, b), "cos": float(E.sim([a], [b])[0, 0])}
        prop = [k for k, ok in (("M1", m1(a) == m1(b)), ("M2", sim["dice"] >= DICE), ("E", sim["cos"] >= TAU)) if ok]
        return prop, sim
    cs, co = float(E.sim([a[0]], [b[0]])[0, 0]), float(E.sim([a[2]], [b[2]])[0, 0])
    cf = float(E.sim([ES.full_text(a)], [ES.full_text(b)])[0, 0])
    so = cs >= TAU and co >= TAU
    strict = so and ES.canonical_predicate(a[1]) == ES.canonical_predicate(b[1]) and ES.polarity(a[1], a[2]) == ES.polarity(b[1], b[2])
    sim = {"dice_min": min(char_ngram_similarity(x, y) for x, y in zip(a, b)), "cos_s": cs, "cos_o": co, "cos_full": cf}
    prop = [k for k, ok in (("M1", all(m1(x) == m1(y) for x, y in zip(a, b))), ("M2", sim["dice_min"] >= DICE),
                            ("T_pred_strict", strict), ("T_emb_so", so), ("T_emb_full", cf >= TAU)) if ok]
    return prop, sim


def main():
    pilot, items, wl = load_items()
    E = ES.Embedder("primary")
    E.add([t for (sk, task), v in items.items() for _, t in v if task == "concepts"]
          + [x for (sk, task), v in items.items() if task == "triples" for _, t in v for x in (t[0], t[2], ES.full_text(t))])
    rows, key, counts = [], {}, collections.Counter()
    for sk in pilot:
        rng = random.Random(f"{SEED}:{sk}")
        chosen = []
        for task in ("concepts", "triples"):
            strata = {"proposed": [], "control": []}
            for (ia, ta), (ib, tb) in itertools.combinations(items[(sk, task)], 2):
                prop, sim = score(E, task, ta, tb)
                strata["proposed" if prop else "control"].append((ia, ib, prop, sim))
            for stratum, cap in (("proposed", CAP_PROPOSED), ("control", N_CONTROL)):
                pool = strata[stratum]
                pick = pool if len(pool) <= cap else rng.sample(pool, cap)
                counts[(task, stratum, "N")] += len(pool)
                counts[(task, stratum, "n")] += len(pick)
                for ia, ib, prop, sim in pick:
                    chosen.append((task, ia, ib, stratum, prop, sim, len(pool), len(pick)))
        rng.shuffle(chosen)
        nc = collections.Counter()
        for task, ia, ib, stratum, prop, sim, N, n in chosen:
            if rng.random() < 0.5:
                ia, ib = ib, ia
            nc[task] += 1
            pid = f"{sk}_{'PC' if task == 'concepts' else 'PT'}{nc[task]:02d}"
            rows.append({"pair_id": pid, "slide_key": sk, "task": task, "item_a_id": ia, "item_b_id": ib})
            key[pid] = {"stratum": stratum, "proposers": prop, "similarities": {k: round(v, 6) for k, v in sim.items()},
                        "N_stratum": N, "n_stratum": n, "pi": round(n / N, 6)}
    os.makedirs(OUT_DIR, exist_ok=True)
    man = os.path.join(OUT_DIR, "pair_manifest.csv")
    with open(man, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    json.dump({"note": "SEALED: proposer and stratum of each Task C pair; never shown to participants or the adjudicator; open only for matcher "
                       "validation after adjudication", "seed": SEED, "key": key}, open(SEALED, "w"), indent=0)
    by_prop = collections.Counter((key[r["pair_id"]]["stratum"], r["task"], p) for r in rows for p in key[r["pair_id"]]["proposers"])
    design = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "config": "configs/human_eval_four_rater_pilot_v1.json",
        "seed": SEED, "cap_proposed_per_slide_task": CAP_PROPOSED, "controls_per_slide_task": N_CONTROL, "tau": TAU, "dice": DICE,
        "n_pairs": len(rows), "n_slides": len(pilot),
        "strata": {f"{t}|{s}": {"N_universe": counts[(t, s, "N")], "n_selected": counts[(t, s, "n")]}
                   for t in ("concepts", "triples") for s in ("proposed", "control")},
        "selected_pairs_by_proposer": {f"{t}|{p}": v for (s, t, p), v in sorted(by_prop.items())},
        "inputs_sha256": {"concept_items.csv": wl["files_sha256"]["concept_items.csv"], "triple_items.csv": wl["files_sha256"]["triple_items.csv"],
                          "pilot_manifest": sha(os.path.join(ROOT, CFG["sample"]["manifest"]))},
        "outputs_sha256": {"pair_manifest.csv": sha(man), "sealed_pair_source_key": sha(SEALED)},
        "embedding_model": {"id": E.id, "revision": E.rev}, "sentence_transformers": md.version("sentence-transformers"),
        "statement": "Candidate pairs for expert judgement only. A proposed pair is not an equivalence; no label exists.",
    }
    os.makedirs(os.path.dirname(DESIGN), exist_ok=True)
    json.dump(design, open(DESIGN, "w"), indent=1)
    print(json.dumps({k: design[k] for k in ("n_pairs", "strata", "selected_pairs_by_proposer")}, indent=1))


if __name__ == "__main__":
    main()
