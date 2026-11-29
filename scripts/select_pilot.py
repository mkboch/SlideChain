"""Deterministic, model-independent pilot slide selection (pre-registered; run BEFORE any pilot inference).

Rules (applied in this order; each later rule excludes already-selected slides and their lectures, so all five
slides come from distinct lectures; hidden slides and transcripts < 20 words are never eligible):
  long_narration : max transcript_words
  mathematical   : max n_omath, tie-break onslide_math_chars, then transcript_math_chars
  image_rich     : max picture_area_frac among slides with onslide_text_chars <= corpus median
  text_heavy     : max onslide_text_chars
  ordinary       : min sum of |percentile rank - 0.5| over (transcript_words, onslide_text_chars, picture_area_frac),
                   restricted to n_omath == 0
Final tie-break everywhere: (lecture, slide) ascending.
Input-only visual check: if a pick visibly contradicts its category, pass its key via --reject category=L:S and the next
ranked slide is used; the rejection is recorded. Model outputs (legacy or new) are never consulted.

Usage: python -I scripts/select_pilot.py results/pilot/slide_features.csv results/pilot/pilot_selection.json [--reject cat=L:S ...]
"""
import argparse
import csv
import json
import statistics


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("features")
    ap.add_argument("out")
    ap.add_argument("--reject", action="append", default=[])
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.features)))
    for r in rows:
        for k in ("lecture", "slide", "transcript_words", "onslide_text_chars", "n_omath", "onslide_math_chars",
                  "transcript_math_chars"):
            r[k] = int(r[k])
        r["picture_area_frac"] = float(r["picture_area_frac"])
    pool = [r for r in rows if r["hidden"] != "True" and r["transcript_words"] >= 20]
    med_text = statistics.median(r["onslide_text_chars"] for r in rows)

    def pct(key):
        vals = sorted(r[key] for r in rows)
        return {id(r): sum(v < r[key] for v in vals) / (len(vals) - 1) for r in rows}
    pw, pt, pp = pct("transcript_words"), pct("onslide_text_chars"), pct("picture_area_frac")

    rules = [
        ("long_narration", lambda r: True, lambda r: (-r["transcript_words"],)),
        ("mathematical", lambda r: True,
         lambda r: (-r["n_omath"], -r["onslide_math_chars"], -r["transcript_math_chars"])),
        ("image_rich", lambda r: r["onslide_text_chars"] <= med_text, lambda r: (-r["picture_area_frac"],)),
        ("text_heavy", lambda r: True, lambda r: (-r["onslide_text_chars"],)),
        ("ordinary", lambda r: r["n_omath"] == 0,
         lambda r: (abs(pw[id(r)] - .5) + abs(pt[id(r)] - .5) + abs(pp[id(r)] - .5),)),
    ]
    rejected = {}
    for spec in a.reject:
        cat, key = spec.split("=")
        L, S = key.split(":")
        rejected.setdefault(cat, set()).add((int(L), int(S)))
    chosen, used_lectures, record = [], set(), []
    for cat, elig, keyf in rules:
        cands = sorted((r for r in pool if elig(r) and r["lecture"] not in used_lectures),
                       key=lambda r: (*keyf(r), r["lecture"], r["slide"]))
        skipped = [c for c in cands if (c["lecture"], c["slide"]) in rejected.get(cat, set())]
        pick = next(c for c in cands if (c["lecture"], c["slide"]) not in rejected.get(cat, set()))
        used_lectures.add(pick["lecture"])
        chosen.append(pick)
        record.append({"category": cat, "lecture": pick["lecture"], "slide": pick["slide"],
                       "rank_in_category": cands.index(pick) + 1,
                       "rejected_by_input_check": [f"{c['lecture']}:{c['slide']}" for c in skipped],
                       "features": {k: pick[k] for k in ("transcript_words", "onslide_text_chars", "picture_area_frac",
                                                         "n_pictures", "n_omath", "onslide_math_chars")},
                       "next_ranked": [f"{c['lecture']}:{c['slide']}" for c in cands if c is not pick][:3]})
    json.dump({"rule_script": "scripts/select_pilot.py", "onslide_text_median": med_text,
               "eligible_pool": len(pool), "selection": record}, open(a.out, "w"), indent=1)
    for r in record:
        print(r["category"].ljust(15), f"Lecture {r['lecture']} Slide{r['slide']}", r["features"],
              "rejected:", r["rejected_by_input_check"])


if __name__ == "__main__":
    main()
