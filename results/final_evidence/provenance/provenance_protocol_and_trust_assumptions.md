# Versioned provenance registry: protocol, what was verified, trust assumptions

## Protocol (as implemented)

**Contract:** `VersionedProvenanceRegistry` v1.1 (`chain/contracts`).
- Each **subject** is one append-only stream per (course, lecture, slide, model):
  `slideKey = keccak256(abi.encode(string course, uint32 lecture, uint32 slide, string model))`.
- Each **version** carries:
  - `recordHash` = SHA-256 of the canonical-json-v1 record;
  - `parentKey` = the previous head, or zero;
  - `inputsDigest`, `modelDigest`, `promptDigest`, `codeDigest`;
  - `kind`: Initial, Revision or Correction;
  - a URI.
- `versionKey = keccak256(abi.encode(slideKey, recordHash, parentKey, inputsDigest, modelDigest, promptDigest, codeDigest, uint8 kind))`.

**Rules enforced by the contract** (tested):
- Only allowlisted registrars may append; revocation and owner-only administration work.
- Stale-head protection: a version whose parent is not the current head reverts.
- There is no mutating function. Re-registration reverts, so an in-place rewrite is impossible on the deployed chain.
- A batch is all-or-nothing.
- Initial or Migrated can only be the first version.
- Historical versions stay retrievable.

**Verifier:** `chain/lib/verifier.js` 2.2.0. It checks:
- the pinned deployment identity (chainId, code hash, deployment transaction and block);
- the trusted-registrar policy;
- event/storage completeness against counts and an optional inventory;
- parent links, heads and content hashes;
- receipts.

## History registered (`configs/provenance_histories_v1.json`, declared before building v2 and v3)

| Kind | Versions | Meaning |
|---|---:|---|
| Initial (v1) | 4,468 | Frozen-derived canonical record of the primary generation of each (slide, model) |
| Correction (v2) | 4,358 | **Metadata correction**: adds the SHA-256 of the 9 checked code/config files and its evidence class. Tasks and items are byte-identical to the parent; there is **no new inference** |
| Revision | 276 | **Real alternative generation**: the pre-registered B2_low image budget, 69 core slides × 4 models. Version 3 for 270 subjects; version 2 for 6 subjects without a correction |
| **Total** | **9,102** | 104 subjects with 1 version, 4,094 with 2, 270 with 3 |

## Independently verified in this package (`scripts/s06_provenance.py`, `s06a_gas_ledger_trial.mjs`)

**Record and ledger checks: 0 failures.**
- All 9,102 records were re-serialised with an own canonical-JSON implementation. Bytes and SHA-256 equal the manifest.
- Record commitments equal the manifest digests.
- Every v2 `codeDigest` equals SHA-256 of canonical {schema, sessionCodeDigest = parent codeDigest, checkedCodeFilesDigest}.
- v2 task content is identical to the parent.
- Version numbers are contiguous, and parent version = previous version.

**Replay and read-back:**
- The same 9,102 registrations were replayed on a **fresh, in-process, private Hardhat EDR chain**. That chain existed only in the replay process; nothing persistent was reset or rewritten.
- All subject and version keys were recomputed with an own ABI encoder and keccak-256 (pycryptodome).
- They were compared with the keys **read back from contract storage**. Result: 0 mismatches over 9,102 version keys, parent keys, record hashes, kinds, head pointers and registrars.

**Code-file evidence: 4,358 covered, 110 not established.**
- Covered: 4,248 logged as `pre_dispatch_check_logged` and 110 as `clean_tracked_tree`.
- No v2 was registered for the 110 subjects whose evidence was not established.
- This is a **file-state commitment**, not proof that a particular executable ran. There is no remote attestation.

**Aggregate-verified** (preserved reports; not rerun here):
- verifier-2.2.0 full mode on the honest history: ok, complete, 0 findings.
- Negative controls, as recorded:
  - untrusted writer;
  - omitted event;
  - altered payload;
  - coherently lying RPC with and without an inventory;
  - substituted registrar;
  - substituted endpoint with K0 and K1 pins.
- Five matched-trial direct audits: 0 mismatches each.

**Tests:**
- Hardhat: 36/36 contract, verifier and attack-harness tests.
- Go: 10/10 transparency-log tests.
- Both last ran in the 2026-11-13 audit (logs in the audit package). They were not rerun here because the Hardhat suite rewrites a committed file (`generated_utc`).

## Trust assumptions and what is NOT established

| Guarantee | Contract logic (local tests) | Needs independently operated infrastructure |
|---|---|---|
| Append-only, ordered, parent-linked versions; stale or forked parents rejected | yes | — |
| Only allowlisted registrars append; revocation works | yes, under the owner's key | protection of the owner key |
| Verifier holds the registered bytes (commitments) | yes | replication: loss is detected, not recovered (A8) |
| Omission or truncation detected | yes, with honest or cross-checked RPC and an inventory | independent RPC providers |
| In-place rewrite by the key holder prevented (A5) | yes, on the deployed chain | a chain the registrar cannot reset |
| Chain reset or substitution by the operator (A6b) | **no**: on a private chain the operator can redeploy | public or independently validated chain, or a pinned deployment identity held by the verifier |
| Third-party verifiability without trusting the operator | **no** | independent chain or witness. **Not run** |
| Semantic correctness of registered content | **never**: a hash proves bytes, not truth (A7) | — |

**Infrastructure:**
- Everything ran on a **local, single-operator, private chain** with automine.
- There is no public-chain deployment, no testnet, and no independent witness.
- The Tessera witness (B5) used a separate process and key but was administered by the same researcher on the same host, so it is **not independently governed**.
