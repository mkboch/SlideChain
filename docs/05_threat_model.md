# 05 — Threat model (v0.3, 2026-10-31; v0.2 added §5a and the v1.1 contract/verifier findings; v0.3 corrects A6 and pins trust anchors, §5b)

Scope: integrity, ordering and attribution of **semantic provenance records** (per-slide JSON produced by the pipeline). Out of scope:
whether the semantic content is *correct* (measured separately by expert annotation), confidentiality, and availability guarantees
beyond detection.

## 1. Assets

| Asset | Description |
|---|---|
| R | provenance record bytes, serialized as canonical-json-v1 (`chain/lib/canonical.js`) and hashed with SHA-256 |
| C | commitments: input digests (image, transcript), model digest (id + revision + weight-file SHA-256 list), prompt/decoding-spec digest, code digest |
| H | version history per slide (order, parent links) |
| A | attribution: which registrar key committed each version |
| T | time evidence (block timestamps, log timestamps) |

## 2. Parties and trust boundaries

- **Pipeline operator / registrar**: runs inference, builds records, holds the registrar signing key. *Trusted to run the declared code on
  the declared inputs.* No mechanism here can prove that, and this is the **initial-content authenticity limitation**.
- **Registry owner**: manages the registrar allowlist (contract owner key).
- **Storage host**: serves off-chain records via URIs. Untrusted for integrity and availability.
- **Chain operator(s)**: for the private Hardhat chain, the *same organisation* as the registrar. For a public chain, independent validators.
- **Verifier** (reviewer, instructor, auditor). Holds information obtained **independently of the publisher's storage**, and no
  attack may change it.
  - **K0:** the pinned publisher identity only.
  - **K1:** K0 plus a receipt or checkpoint obtained earlier.

  Per backend (detection-matrix-v2):

  | Backend | K0 trust anchor | K1 adds |
  |---|---|---|
  | B1 unsigned manifest | nothing (unsigned) | manifest hash and version of each head |
  | B2 signed hash-chained log | pinned Ed25519 publisher public key | log length and hash of its last entry |
  | B3 signed Git | a verifier-held `allowed_signers` file; the repository's own `gpg.ssh.allowedSignersFile` is publisher-controlled and ignored | commit id of HEAD |
  | B4 registry (private chain) | pinned chainId, contract address and registrar address; state is read from the operator's RPC node. The general verifier enforces the registrar pin only when given `trustedRegistrars` (verifier-2.2.0, docs/20 §G1c); without it, registrar trust rests on the owner-controlled contract allowlist | receipts (versionKey, recordHash) |

  Pinned deployment data (deployment tx hash and block hash) is an extra anchor that only B4 has. It is tested separately (§5 item 5), not in the matrix.

## 3. Adversaries

| ID | Adversary | Capability |
|---|---|---|
| ADV-S | storage attacker | modify, delete or replace off-chain files and indexes; serve stale versions; no keys |
| ADV-K | compromised registrar key | sign or register arbitrary new versions |
| ADV-I | malicious or mistaken registrar (insider) | registers untruthful initial content (wrong model, fabricated output), backdates claims in the record body |
| ADV-O | operator of a private chain or log | reset or restart the chain, redeploy at the same address, rewrite logs, re-key |
| ADV-T | timestamp manipulation | block producer chooses `block.timestamp` within protocol bounds (arbitrary on a private chain) |
| ADV-R | public-chain reorganisation | recent blocks replaced before finality |
| ADV-U | URI loss / link rot | content at URI disappears or changes |

## 4. Guarantees by deployment mode (what can be claimed)

| Property | Unsigned manifest | Signed hash-chained log | Signed Git | Registry on **private local** chain | Registry on **independently operated public** chain (projected, not tested) |
|---|---|---|---|---|---|
| Detect edited record bytes (ADV-S) | only with an independent manifest copy | yes | yes | yes | yes |
| Detect stale or rolled-back "latest" without a prior checkpoint | no | no | no | **yes** (verifier queries `head()`) | yes |
| Detect truncation without a checkpoint | no | no | no | yes (state cannot be truncated, but content may be unavailable) | yes |
| Prevent in-place history rewrite by key holder | no | no (detectable with checkpoint) | no (detectable with checkpoint) | **yes** (append-only; `StaleParent`) | yes |
| Detect malicious *append* by key holder (ADV-K/ADV-I) | no | no | no | no | no |
| Detect operator reset and republish under a **new, unauthorized key** without a checkpoint (ADV-O, A6a; pinned identity) | no | **yes** (signature fails against the pinned key) | **yes** (verifier-held allowed signers) | **yes** (registrar not pinned; chainId and address reproduce) | yes |
| Detect reset and republish by a holder of the **legitimate key** without verifier receipts (ADV-O + ADV-K, A6b) | no | no | no | **no** (measured) | yes, to the extent the chain is independently operated and final |
| Trustworthy time (ADV-T) | no | no (unless external TSA) | no (commit dates are self-asserted) | **no** (operator sets block time) | bounded by consensus rules; finality delay applies |
| Initial-content truthfulness (ADV-I) | no | no | no | no | no |
| Content availability (ADV-U) | no | no | partially (repo clones) | no (only the commitment persists) | no |

"Measured" cells come from `results/baselines/detection_matrix_local.json` (attack harness `chain/test/baselines.test.js`) and
`chain/test/registry.test.js`. The public-chain column is **analysis only**. It requires the approval in `docs/08`.

## 5. Measured local findings (2026-10-28)

1. A fresh private Hardhat chain reproduces **the same chainId (31337) and the same contract address**, with empty state. chainId and address
   therefore do not authenticate a private chain. Reset is detected only by verifiers holding receipts (versionKey + recordHash).
2. With prior checkpoints (K1), signed logs and signed Git detect rollback, truncation, rewrite and reset as well as the local registry does.
   Without checkpoints (K0), only the registry detects stale "latest" versions, because it holds a consistent `head()` that is maintained outside
   the storage attacker's reach. On a private chain that "outside" is still the same organisation.
3. **No backend detects a malicious append by a valid key holder (A5b).** Attribution plus revocation is the only response.
4. In-place rewrite by a key holder is *prevented* by the registry, and only *detectable with a checkpoint* in signed logs and Git.

5. (contract v1.1 + independent verifier) A replacement private chain matches the pinned chainId, contract address **and runtime
   code hash**. The verifier detected it only through (a) the pinned deployment block hash, (b) held receipts, and (c) off-chain records unknown
   to the new chain. With neither receipts nor pinned deployment data, the replacement verified cleanly (asserted in `registry.test.js`).
6. Contradictory metadata (record says model A, chain commits model B) is accepted by the contract, because it never sees the record, and is flagged
   by the independent verifier (`metadata_contradiction`). Commitment consistency is therefore a verifier duty, not a contract guarantee.

## 5a. Where the baselines provide equivalent protection (same attacker, same verifier knowledge)

Measured in `results/baselines/detection_matrix_local.json` (synthetic records, local only):

| Threat | Equivalent protection | Difference |
|---|---|---|
| Edited record bytes (A1) | signed log = signed Git = registry | unsigned manifest detects only with an external checkpoint |
| Forged index entry (A3) | signed log = signed Git = registry | — |
| Stale "latest" / truncation (A2, A4) **with a prior checkpoint (K1)** | signed log = signed Git = registry | — |
| Stale "latest" / truncation **without a checkpoint (K0)** | — | only the registry detects, via its `head()`; on a private chain that head is still operator-controlled |
| In-place history rewrite by a key holder (A5) | signed log = signed Git (detect with K1) | registry **prevents** (revert) rather than detects |
| Malicious append by a key holder (A5b) | none detects | — |
| Reset and republish under a new, unauthorized key (A6a) | signed log = signed Git = registry, **already at K0** (pinned identity) | unsigned manifest detects only with K1 |
| Reset and republish with the legitimate key (A6b) | all four detect only with K1 (checkpoint/receipt) | none detects at K0 on a private chain |
| Verifier accepts a substituted key or registrar (A6c) | all four detect only with K1 | trust-anchor failure, not a property of any backend |

Conclusion: on a single-operator private chain, **a signed append-only log with checkpoints distributed to verifiers gives the same
detection guarantees as the registry for every tested attack**. The exception is K0 freshness, where the registry's advantage rests on trusting the operator's
node. The registry's distinctive property is rewrite *prevention* and a queryable head. Advantages against operator attacks require independent operation
or external witnessing (docs/15), which is untested.

## 5b. Correction (2026-10-31): A6 and trust anchors (detection matrix v2)

An independent audit of the v1 harness (commit `90d4976`) found two faults in the old `A6_operator_reset_and_republish`:
- **B2 (signed log):** the verifier was handed the attacker's new public key.
- **B3 (signed Git):** the new key was written into the repository's own `allowedSignersFile`, which `verify()` trusted.

Both broke the stated K0 assumption that the verifier knows the publisher's key. At the same time, the B4 verifier pinned no registrar identity.

The corrected harness:
- keeps every verifier's own trust anchor (§2);
- splits A6 into A6a (unauthorized re-key), A6b (legitimate key) and A6c (the verifier accepts the substituted key), applied to all four backends.

**What changes.** v1 implied that no backend detects an operator reset at K0. That holds only when the legitimate key is used (A6b) or when the verifier abandons its pinned identity (A6c). An unauthorized re-key (A6a) is detected at K0 by the signed log, signed Git and the registry alike.

**What does not change.** The registry still has no measured detection advantage over signed logs or Git at K1. The v1 matrix is kept at `results/baselines/superseded/`.

## 6. Consequences for the paper's claims

- "Blockchain guarantees semantic integrity/correctness": **false**. It commits bytes.
- "Local Hardhat provides decentralised or third-party trust": **false**. The registrar organisation controls the chain.
- Fair framing: the versioned registry provides append-only ordering, a queryable head, and attribution. A signed append-only log with externally
  witnessed checkpoints (a transparency log or RFC 3161 timestamps) provides comparable guarantees against ADV-S/ADV-O at lower cost. Guarantees
  stronger than those baselines require an independently operated chain or external witnessing, which this revision has not yet tested.

## 7. Required operational controls (any backend)

Registrar and owner keys kept separate. Owner key offline. Key rotation and revocation procedure. Verifiers instructed to retain receipts. Chain
identity pinned by (chainId, contract address, deployment tx hash, deployment block hash) **plus** at least one external witness. Content replicated
and content-addressed (the URI is only a hint).
