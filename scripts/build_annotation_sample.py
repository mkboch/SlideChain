"""Stratified annotation sample (annotations/sampling_spec.md). Model-independent strata only unless --dispersion is given.

Usage: python3 -I scripts/build_annotation_sample.py results/pilot/slide_features.csv annotations/sampling_manifest_DRAFT.csv \
          [--n 160] [--seed 20261029] [--dispersion results/.../per_slide_dispersion.csv]
The draft (no --dispersion) is labelled DRAFT_PRE_REGENERATION and must be rebuilt after the full regeneration.
"""
import argparse
import collections
import csv
import random
import statistics


def content_type(r, p75_text, p75_pic, med_text):
    if int(r["n_omath"]) > 0 or int(r["onslide_math_chars"]) >= 3:
        return "mathematical"
    if int(r["onslide_text_chars"]) >= p75_text:
        return "text_heavy"
    if float(r["picture_area_frac"]) >= p75_pic and int(r["onslide_text_chars"]) <= med_text:
        return "image_rich"
    return "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("features")
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=160)
    ap.add_argument("--calibration", type=int, default=10)
    ap.add_argument("--seed", type=int, default=20261029)
    ap.add_argument("--dispersion")
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.features)))
    excluded = [r for r in rows if r["hidden"] == "True" or int(r["transcript_words"]) < 20]
    pool = [r for r in rows if r not in excluded]
    q = lambda k, p: sorted(float(r[k]) for r in rows)[int(p * (len(rows) - 1))]  # noqa: E731
    p75_text, p75_pic, med_text = q("onslide_text_chars", .75), q("picture_area_frac", .75), statistics.median(int(r["onslide_text_chars"]) for r in rows)
    for r in pool:
        r["content_type"] = content_type(r, p75_text, p75_pic, med_text)
        r["dispersion_stratum"] = "PENDING_REGENERATION"
    if a.dispersion:
        disp = {(d["lecture"], d["slide"]): d["stratum"] for d in csv.DictReader(open(a.dispersion))}
        for r in pool:
            r["dispersion_stratum"] = disp.get((r["lecture"], r["slide"]), "missing")
    rng = random.Random(a.seed)
    cal_rng = random.Random(7)
    calibration = cal_rng.sample(sorted(pool, key=lambda r: (int(r["lecture"]), int(r["slide"]))), a.calibration)
    cal_keys = {(r["lecture"], r["slide"]) for r in calibration}
    pool = [r for r in pool if (r["lecture"], r["slide"]) not in cal_keys]
    # allocation: proportional to lecture size, min 5 (or all) per lecture, then within lecture stratified by content type
    by_lec = {}
    for r in pool:
        by_lec.setdefault(r["lecture"], []).append(r)
    total = len(pool)
    alloc = {L: min(len(v), max(5, round(a.n * len(v) / total))) for L, v in by_lec.items()}
    chosen = []
    for L in sorted(by_lec, key=int):
        items = sorted(by_lec[L], key=lambda r: int(r["slide"]))
        strata = {}
        for r in items:
            strata.setdefault((r["content_type"], r["dispersion_stratum"]) if not a.dispersion else r["content_type"], []).append(r)
        k, picked = alloc[L], []
        if a.dispersion:
            # FINAL (v0.2): round-robin cell sizes over content types (as in the draft), then within each lecture x content-type cell
            # systematic sampling with a random start over units sorted by (dispersion/failure stratum, slide): implicit stratification
            # by stratum 3 with exact inclusion probability n_cell / N_cell for every unit. (Round-robin over content x stratum-3 cells
            # leaves late-sorted cells unreachable when cells outnumber the per-lecture allocation.)
            size = {s: len(v) for s, v in strata.items()}
            n_cell = collections.Counter()
            while sum(n_cell.values()) < k and any(n_cell[s] < size[s] for s in strata):
                for s in sorted(strata):
                    if n_cell[s] < size[s] and sum(n_cell.values()) < k:
                        n_cell[s] += 1
            for s in sorted(strata):
                units = sorted(strata[s], key=lambda r: (r["dispersion_stratum"], int(r["slide"])))
                n, N = n_cell[s], len(units)
                if not n:
                    continue
                step, u = N / n, rng.random() * (N / n)
                for i in range(n):
                    r = units[int(u + i * step)]
                    r["inclusion_prob"] = round(n / N, 6)
                    picked.append(r)
            chosen += picked
            continue
        order = sorted(strata)
        size = {s: len(v) for s, v in strata.items()}
        taken = collections.Counter()
        while len(picked) < k and any(strata.values()):   # round-robin across strata, random within
            for s in order:
                if strata[s] and len(picked) < k:
                    r = strata[s].pop(rng.randrange(len(strata[s])))
                    r["_stratum"] = s
                    taken[s] += 1
                    picked.append(r)
        # Per-unit inclusion probability = n sampled / N in its lecture x stratum cell (simple random sampling within cell,
        # cell sample sizes fixed by the deterministic round-robin allocation). v0.1 wrongly used k / lecture size.
        for r in picked:
            r["inclusion_prob"] = round(taken[r["_stratum"]] / size[r["_stratum"]], 6)
        chosen += picked
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["status", "role", "lecture", "slide", "content_type", "dispersion_stratum", "inclusion_prob", "seed"])
        status = "FINAL" if a.dispersion else "DRAFT_PRE_REGENERATION"
        for r in sorted(calibration, key=lambda r: (int(r["lecture"]), int(r["slide"]))):
            w.writerow([status, "calibration_not_analysed", r["lecture"], r["slide"], r["content_type"], r["dispersion_stratum"], "", 7])
        for r in sorted(chosen, key=lambda r: (int(r["lecture"]), int(r["slide"]))):
            w.writerow([status, "analysis", r["lecture"], r["slide"], r["content_type"], r["dispersion_stratum"], r["inclusion_prob"], a.seed])
    ct = {}
    for r in chosen:
        ct[r["content_type"]] = ct.get(r["content_type"], 0) + 1
    print(f"excluded {len(excluded)}; calibration {len(calibration)}; analysis sample {len(chosen)} from {len(by_lec)} lectures; content types {ct}")


if __name__ == "__main__":
    main()
