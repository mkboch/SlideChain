# Four-participant pilot: coordinator guide

**Status (2026-11-12):** released packets built on the study author's instruction (`annotations/oversight/author_release_instruction_2026-11-12.json`).
**The permission evidence (D2, D3, D7, H3) is still not on file**, and no participant has been recruited and no label exists. The earlier template-only
ZIPs (commit `487ad91`) are superseded.
Protocol: `../four_rater_pilot_addendum_v1.md` (proposed; needs PI approval). Design: `configs/human_eval_four_rater_pilot_v1.json`.

| File | What it is |
|---|---|
| `row_manifest.csv` | the 3,958 template rows shared by all four participants (content-free) |
| `pair_manifest.csv` | the 647 Task C pairs (IDs only; proposer and stratum are sealed) |
| `instruction_template.md` | source of each participant's `instruction.md` |
| `released/`, `work/` | gitignored: released copies with item text; adjudication working files |

## Steps

1. **Clear the gate:** D2, D3, D7, H3 and H6 (`../HANDOFF.md` §5). File the evidence under `annotations/oversight/`. The PI completes `annotations/oversight/content_release_authorization.json` from the `.TEMPLATE.json`.
2. **Build the released packets:**
   ```bash
   python3 -I scripts/build_human_eval_packages.py --release-zip-dir DIR [--author-instruction annotations/oversight/author_release_instruction_2026-11-12.json]
   ```
   Each `SlideChain_Evaluation_P0N.zip` holds `instruction.md`, `outputN.csv` (item text filled, same row IDs as the templates) and `materials/`
   (the 48 slide images and transcripts, each checked against the input hash in the frozen primary records, plus an offline `index.html` viewer).
   Released CSVs are also written to `released/` for the validator. Without a complete `content_release_authorization.json`, the build runs
   only with a recorded author instruction, and `results/human_eval/four_rater_pilot_v1/released_packages.json` states that basis.
3. **Distribute inside the institution:**
   - send each participant their `instruction.md` and their released `outputN.csv`;
   - grant access to the 48 slide images and transcripts;
   - run the calibration session (handbook §6) on the 10 calibration slides.
4. **Collect.** Validate each returned file. Ask participants to fix format errors only, never a judgement:
   ```bash
   python3 -I scripts/validate_human_eval_returns.py DIR
   ```
5. **Receive, then compute agreement before adjudication:**
   ```bash
   python3 -I scripts/human_eval_four_rater.py receive DIR
   python3 -I scripts/human_eval_four_rater.py agreement
   ```
6. **Adjudicate:**
   ```bash
   python3 -I scripts/human_eval_four_rater.py adjudication-sheet
   ```
   The adjudicator fills `work/adjudication_sheet.csv` and `work/reference_union_sheet.csv`. Then run:
   ```bash
   python3 -I scripts/human_eval_four_rater.py merge
   ```
7. **Continue with Stage 2, unsealing and metrics** (addendum §6).

To regenerate the template ZIPs:
```bash
python -I scripts/build_human_eval_pairs.py
python3 -I scripts/build_human_eval_packages.py --zip-dir DIR
```
Both are deterministic. The first step only rebuilds the pair manifest.
