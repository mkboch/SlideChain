# 06 — Versioned provenance contract design (v0.3, 2026-10-31)

**Reference.** This document describes the contract **as implemented**: `chain/contracts/VersionedProvenanceRegistry.sol` (design v1.1,
solc 0.8.28, optimizer 200 runs, EVM cancun). Where the text and the code differ, the code is authoritative. Genuine design defects are listed separately in §8.

**v0.3 changes (2026-10-31).** v0.2 still described v1 identifiers in places:
- `slideKey` without `streamId`;
- `versionKey` over three fields;
- a verifier procedure that recomputed the key from three fields.

v0.3 reconciles every field, hash construction, rule and interface with the source and with the record builder (`src/slidechain_rev/provenance_record.py`). Verified by reading the code and by the tests in §9.

**Changelog v1 → v1.1 (2026-10-28):**
1. `versionKey` binds every commitment (§2.2). v1 bound only subject, record and parent.
2. Kind rules (§3).
3. `slideKey` is a *subject* key per slide × model stream (§2.1).
4. The independent verifier `chain/lib/verifier.js` was added. It is now at verifier-2.2.0 (§4).
5. Records carry their own `commitments` (canonical-json-v1; Python and Node byte-identical, tested).

**This is a new design. The legacy SlideChain contract has NOT been reconstructed.** Its source is on the Windows machine (docs/08, T1). Nothing
here reproduces legacy results.

## 1. Legacy behaviour (from the project brief; unverified until T1 arrives)

The legacy contract:
- has `mapping(bytes32 => SlideRecord)`, `registerSlide`, `getSlide` and `isRegistered`;
- rejects a second registration of the same `(lectureId, slideId)`;
- stores `slideHash` and `uri` as strings, plus registration time and registrar.

Consequence: no version history. A correction either fails or needs a new key scheme. The legacy contract will be kept byte-for-byte under `artifacts/legacy_windows/` and its tests re-run unchanged, so that the rejected paper's numbers are reproduced and labelled `legacy`.

## 2. Identifiers and hash constructions

### 2.1 Subject key (`slideKey`)

```
slideKey = keccak256(abi.encode(string courseId, uint32 lecture, uint32 slide, string streamId))
```
- `streamId` is the model id, so there is one append-only version stream per (course, lecture, slide, model).
- It is computed off-chain by `canonical.js:slideKey`. The contract treats it as an opaque non-zero `bytes32` and never sees its preimage.
- Real records name their subject in the record body: `course`, `lecture`, `slide` and `stream` (`provenance_record.py:build_record`), with `course = "course:medical-imaging:axis1-corpus-2025"`.
- verifier-2.1.0 recomputes the key from those fields and flags `subject_identity_mismatch` (§8 D2).

### 2.2 Version key (`versionKey`)

```
versionKey = keccak256(abi.encode(bytes32 slideKey, bytes32 recordHash, bytes32 parentKey, bytes32 inputsDigest,
                                  bytes32 modelDigest, bytes32 promptDigest, bytes32 codeDigest, uint8 kind))
```
- It is computed **on-chain** by `versionKeyOf(Registration)` (public, pure) and off-chain by `canonical.js:versionKeyOf`. The two are equal, which is tested field by field.
- The URI is **not** part of the key. It is bound separately through `locationCommitment` (§2.3).

### 2.3 Stored version (`struct Version`) and registration input (`struct Registration`)

| Field | Type | In `Registration` | Definition (as implemented) |
|---|---|---|---|
| `slideKey` | bytes32 | yes | §2.1; must be non-zero |
| `recordHash` | bytes32 | yes | SHA-256 of the canonical-json-v1 bytes of the whole record; must be non-zero |
| `parentKey` | bytes32 | yes | the `versionKey` of the subject's current head; `0x0` for the first version |
| `inputsDigest` | bytes32 | yes | `SHA-256(canonical({image_sha256, transcript_sha256}))` of the generation record; non-zero |
| `modelDigest` | bytes32 | yes | `SHA-256(canonical({model_id, revision, weights_sha256: {file: sha256, …}}))` from the session log; non-zero |
| `promptDigest` | bytes32 | yes | `SHA-256(canonical({prompt_spec_sha256, decoding, seed, dtype, config_files_sha256}))` from the session log; non-zero |
| `codeDigest` | bytes32 | yes | `SHA-256(canonical({runner_version, parser_version, git}))` from the session log; non-zero |
| `kind` | enum (uint8) | yes | `Initial`=0, `Revision`=1, `Correction`=2, `Retraction`=3, `Migrated`=4 |
| `uri` | string | yes | location hint; emitted in the event only |
| `locationCommitment` | bytes32 | — | `keccak256(bytes(uri))`; this commits to the *string*, not to the content |
| `registrar` | address | — | `msg.sender` |
| `blockTimestamp` | uint64 | — | `block.timestamp`; producer-controlled and **not** trusted time |
| `versionNumber` | uint32 | — | 1-based position in the subject's history |

The digests are derived in `provenance_record.py:commitments()`, where `canonical` is canonical-json-v1. The record embeds the same four digests under `commitments`. A record covers both tasks (concepts and triples) of one slide × model, and `inputsDigest` is taken from the concepts generation, or from the triples generation if concepts are missing.

## 3. Rules (as enforced by `_register`)

- **Authorization:** `register` and `registerBatch` require `isRegistrar[msg.sender]`, otherwise `NotRegistrar`.
  - The registrar allowlist is managed by the single `owner` through `setRegistrar` and `transferOwnership`, otherwise `NotOwner`.
  - Revocation stops future writes and never erases history.
- **Non-zero commitments:** a zero `slideKey`, `recordHash`, `inputsDigest`, `modelDigest`, `promptDigest` or `codeDigest` reverts with `ZeroValue(field)`.
- **Append-only, linear (compare-and-swap):** `parentKey` must equal the current head, otherwise `StaleParent(expectedHead, providedParent)`.
  - Forks and overwrites are impossible. Corrections and retractions are new versions.
  - A retried transaction that already landed fails with `StaleParent(expectedHead = its own versionKey)`, which clients treat as success (tested).
- **Kind rules:** the first version must be `Initial` or `Migrated`, and later versions must not be either, otherwise `InvalidKind(kind, firstVersion)`. No other ordering is enforced (§8 D3).
- **Duplicate guard:** `DuplicateVersion` is a defensive invariant. Because the key binds `parentKey` and the parent must be the head, it is unreachable except through a hash collision.
- **Batch:** `registerBatch` applies the same checks per item, and the whole batch reverts on any failure. There is no length cap beyond the block gas limit.
- **No mutation:** no function modifies or deletes a stored `Version`.

## 4. Audit and export interface

**Views:**

| View | Returns |
|---|---|
| `head(slideKey)` | the latest `versionKey`, or `0x0` |
| `versionCount(slideKey)` | the number of versions of the subject |
| `versionAt(slideKey, i)` | the `versionKey` at index i; reverts out of range |
| `getVersion(versionKey)` | the stored `Version`; reverts `UnknownVersion` |
| `verify(versionKey, recordHash)` | true iff the version exists and commits to exactly that record hash; true for superseded versions as well |
| `versionKeyOf(Registration)` | the key that registration would receive |
| `totalVersions` | all versions, all subjects |
| `owner`, `isRegistrar(address)` | the owner and the registrar allowlist |

**Events:**
- `VersionRegistered(slideKey indexed, versionKey indexed, parentKey indexed, recordHash, versionNumber, kind, registrar, uri)`;
- `RegistrarSet(registrar indexed, allowed)`;
- `OwnerTransferred(previousOwner indexed, newOwner indexed)`.

**Errors:** `NotOwner`, `NotRegistrar`, `ZeroValue`, `StaleParent`, `DuplicateVersion`, `UnknownVersion`, `InvalidKind`. `LengthMismatch` is declared but unused (§8 D8).

**Independent verifier** (`chain/lib/verifier.js`, **verifier-2.2.0**; docs/20 §G1b, §G1c):
1. Pins chain identity: chainId, plus optionally the code hash, deployment tx hash, deployment block hash and deployment block.
2. Reads everything at one snapshot block.
3. In **full** mode, enumerates every subject's history from **storage** (`versionCount`/`versionAt`/`getVersion`). The subjects are those in the events plus an optional expected-subject inventory. For each version it:
   - recomputes `versionKey` from all eight fields;
   - checks the parent chain, the numbering and the head;
   - cross-checks the event (key, record hash, parent, number, registrar, URI commitment).
4. Requires events = `totalVersions` = Σ `versionCount`, logs requested from at or before deployment, and every log chunk answered.
5. For each stored version with off-chain content, it:
   - recomputes `recordHash` from the bytes;
   - compares the record's embedded `commitments` and `kind` with the chain;
   - recomputes the subject key from the record's `course`/`lecture`/`slide`/`stream`.
6. Checks held receipts with `verify`.
7. Optional verifier-held registrar policy (`trustedRegistrars`, 2.2.0): every audited version must come from a pinned registrar, else `registrar_not_trusted`. Without it, registrar authorization rests on the contract's owner-controlled allowlist only (reported as `trust.registrarPolicy`).
8. **Range** mode checks only the events in a block range and never reports `complete`.

## 5. Costs (LOCAL-MEASURED, gas only; v1.1)

| Operation | Gas |
|---|---|
| First version | 283,153 |
| Revision | 291,758 |
| Batch of 10 | 240,822 per item |

Source: `chain/test/registry.test.js` output, re-run 2026-10-31. The drift experiment's mean gas is 266,018 (Initial) and 291,659 (Revision) (`results/drift/chain_report.json`). The end-to-end registration of all eligible records is reported in docs/26.

Storage is the main cost: one `Version` occupies 10 slots: 8 `bytes32` fields, then `registrar`, `blockTimestamp` and `versionNumber` packed into one slot, then `kind` in a tenth. A slimmer variant could store only `recordHash`, `parentKey` and a single `metaDigest` (a hash of the five digests), with the details in the event log. That would trade cheaper storage for event-log dependence. Fee projections use `docs/04 §10` with explicit assumptions; no public fee is quoted without a dated source.

## 6. Migration and compatibility

- **Legacy records (after T1/T5):** each becomes a `Migrated` first version. Its record body contains the legacy `slideHash` string, the legacy `uri`, the legacy tx hash and block, and the legacy chain identity, and `recordHash` commits to that body. Legacy semantics are preserved verbatim; nothing is re-derived.
- **Bridge to revised outputs:** the new pipeline then registers `Revision` versions whose parent is the migrated version. This gives an explicit, auditable link from legacy to revised outputs.
- **Interface compatibility:** a read-only adapter can expose `isRegistered(lectureId, slideId) = versionCount > 0` and `getSlide` = head version, for a chosen stream. Writes intentionally do not mimic the legacy duplicate-rejection semantics.

## 7. Known limitations

The contract does not provide:
- truth of content;
- an honest initial registration;
- key custody;
- off-chain availability;
- timestamp accuracy.

See docs/05 §4. A local chain provides no independent trust. Event-log reliance means archive-node availability matters for URIs.

## 8. Design defects and gaps identified on review (2026-10-31)

None of these is a correctness bug in the implemented rules. They are listed so that the manuscript does not overstate the design. The contract source was **not** changed in this revision: any edit, including a comment, changes the compiled metadata hash and so the code hash pinned by the existing evidence.

| ID | Defect or gap | Consequence | Mitigation in this revision |
|---|---|---|---|
| D1 | The inline comment on `Version.slideKey` in the `.sol` file still reads `keccak256(abi.encode(courseId, lectureId, slideId))` and omits `streamId`. The contract header comment and the code are correct | documentation only; the contract computes nothing from the comment | documented here; to be fixed in the next contract revision, with a new code hash |
| D2 | **Identity commitment is not checked on-chain.** `slideKey` is an opaque hash, so a registrar can register a record under the wrong subject key | a mis-attributed record would pass `verify()` | verifier-2.1.0 recomputes the subject key from the record (`subject_identity_mismatch`; tested). The end-to-end check in docs/26 applies it to every real record |
| D3 | `Retraction` is not terminal, and kinds after the first are not ordered | a "retracted" subject can receive further revisions; kind is a label, not a state machine | verifiers and readers must interpret kind; stated as a limitation |
| D4 | A single `owner` key controls the registrar allowlist, with no timelock or multisig | owner compromise lets an attacker add a registrar. Attribution still shows which registrar wrote each version | operational control (docs/05 §7); not a contract change |
| D5 | **No on-chain subject enumeration.** Only `totalVersions` is global | full-history coverage of an unknown subject set depends on event logs. verifier-2.0.0 cross-checks events against `totalVersions` and per-subject storage, and accepts an expected-subject inventory | a `subjectAt(i)` array (about one extra storage slot per new subject) would remove the log dependence; recommended for v1.2, not implemented |
| D6 | `verify()` is true for superseded versions | `verify()` alone is not a freshness check | clients must also compare with `head()`; the verifier does |
| D7 | No on-chain interface or version identifier | a verifier identifies the contract only by pinned code hash and deployment data | pin the code hash and deployment tx (docs/05 §7) |
| D8 | `LengthMismatch` is declared but never used | dead code | none needed |

## 9. Tests

All tests run locally with `npx hardhat test nodejs`, **36/36 passing** (2026-11-01):

| File | Tests | Covers |
|---|---|---|
| `chain/test/registry.test.js` | 13 | rules, authorization, replay, rollback, key compromise, chain replacement, verifier findings |
| `chain/test/registry_integrity.test.js` | 5 | per-field key binding (on-chain = off-chain), historical retrieval, `verify()` semantics, subject independence, batch atomicity |
| `chain/test/verifier_completeness.test.js` | 10 | verifier-2.x completeness and identity checks |
| `chain/test/verifier_registrar_policy.test.js` | 4 | verifier-held registrar policy (2.2.0): on-chain substitution, A6a/A6b/A6c-style reset, input validation, backward compatibility |
| `chain/test/baselines.test.js` | 4 | harness suites (detection matrix v2) |

Python/Node canonical byte equality is tested in `tests/test_provenance_record.py`.
