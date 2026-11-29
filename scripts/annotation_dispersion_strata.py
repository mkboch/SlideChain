"""Stratum 3 of annotations/sampling_spec.md from the frozen publication analysis: per slide, 'failure' if any of the 8 model-task records
is not eligible (failure oversample), otherwise the relative dispersion tertile (metrics.relative_strata, n = 3) of the slide's mean
of the concepts (term) and triples (spo) slide dispersion, primary item set, n_pairs = 6. Definitional strata for sampling only; NOT
stability classes. Usage: python3 -I scripts/annotation_dispersion_strata.py results/analysis/publication_v1 results/annotation/dispersion_strata_v1.csv
"""
import csv
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.metrics import relative_strata  # noqa: E402

PRIM = {"concepts": "term", "triples": "spo"}


def main(adir, out):
    disp, fail = {}, set()
    for r in csv.DictReader(open(os.path.join(adir, "slide_agreement.csv"))):
        if r["itemset"] != "primary" or r["identity"] != PRIM[r["task"]]:
            continue
        k = (r["lecture"], r["slide"])
        if r["n_pairs"] != "6":
            fail.add(k)
        else:
            disp.setdefault(k, {})[r["task"]] = float(r["dispersion"])
    both = {k: (v["concepts"] + v["triples"]) / 2 for k, v in disp.items() if len(v) == 2 and k not in fail}
    strata = relative_strata(both, n=3)
    keys = sorted(set(disp) | fail, key=lambda k: (int(k[0]), int(k[1])))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lecture", "slide", "stratum", "mean_dispersion_concepts_triples", "any_failed_record"])
        for k in keys:
            w.writerow([*k, "failure" if k in fail else strata[k], "" if k in fail else round(both[k], 6), k in fail])
    print(f"{len(keys)} slides: {len(fail)} failure, {len(both)} tertiled -> {out}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
