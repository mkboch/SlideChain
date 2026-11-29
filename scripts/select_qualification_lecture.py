"""Pre-registered, outcome-independent choice of the one-lecture qualification run (no model outputs consulted).

Rule: exclude lectures used by the 5-slide pilot (3, 7, 14, 16, 21); keep lectures whose slide count lies within the
inter-quartile range of the 23 lecture sizes; among them pick the lecture whose content-type distribution (same model-independent
definitions as scripts/build_annotation_sample.py) has the smallest L1 distance to the whole-corpus distribution; ties -> lowest number.
Usage: python3 -I scripts/select_qualification_lecture.py results/pilot/slide_features.csv results/runs/qualification_selection.json
"""
import collections
import json
import statistics
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import csv  # noqa: E402
from build_annotation_sample import content_type  # noqa: E402

PILOT_LECTURES = {3, 7, 14, 16, 21}


def main(features, out):
    rows = list(csv.DictReader(open(features)))
    q = lambda k, p: sorted(float(r[k]) for r in rows)[int(p * (len(rows) - 1))]  # noqa: E731
    p75_text, p75_pic = q("onslide_text_chars", .75), q("picture_area_frac", .75)
    med_text = statistics.median(int(r["onslide_text_chars"]) for r in rows)
    for r in rows:
        r["ct"] = content_type(r, p75_text, p75_pic, med_text)
    types = sorted({r["ct"] for r in rows})
    corpus = collections.Counter(r["ct"] for r in rows)
    cdist = {t: corpus[t] / len(rows) for t in types}
    sizes = collections.Counter(int(r["lecture"]) for r in rows)
    s = sorted(sizes.values())
    q1, q3 = s[len(s) // 4], s[(3 * len(s)) // 4]
    cands = []
    for L, n in sorted(sizes.items()):
        if L in PILOT_LECTURES or not (q1 <= n <= q3):
            continue
        c = collections.Counter(r["ct"] for r in rows if int(r["lecture"]) == L)
        d = sum(abs(c[t] / n - cdist[t]) for t in types)
        cands.append({"lecture": L, "n_slides": n, "l1_distance": round(d, 4), "content_types": dict(c)})
    cands.sort(key=lambda x: (x["l1_distance"], x["lecture"]))
    pick = cands[0]
    doc = {"rule": __doc__.split("\n\n")[1].strip(), "lecture_size_iqr": [q1, q3], "corpus_content_type_share": cdist,
           "selected": pick, "ranking": cands, "n_jobs_per_model": pick["n_slides"] * 2,
           "n_generations_total": pick["n_slides"] * 2 * 4}
    json.dump(doc, open(out, "w"), indent=1)
    print(json.dumps({k: doc[k] for k in ("selected", "lecture_size_iqr", "n_generations_total")}, indent=1))
    print("ranking:", [(c["lecture"], c["l1_distance"]) for c in cands])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
