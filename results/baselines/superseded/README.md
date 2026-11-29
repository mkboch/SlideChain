# Superseded detection matrix (v1, commit 90d4976)

`detection_matrix_local_v1_90d4976.json` is byte-identical to `results/baselines/detection_matrix_local.json` at commit `90d4976`.
It is kept for the record and **must not be cited**.

**Why it is superseded.** In attack `A6_operator_reset_and_republish`, the harness changed the verifier's trust anchor:
- B2 (signed log): the verifier was handed the attacker's new public key;
- B3 (signed Git): the new key was written into the repository's own `gpg.ssh.allowedSignersFile`, which `verify()` then trusted.

The K0 condition is defined as "the verifier knows the publisher's public key". Under that definition, both changes broke it and made the signed baselines look weaker at K0 than they are. The registry (B4) verifier pinned no registrar identity, so the four backends were not run under equivalent assumptions either.

**Replacement.** `results/baselines/detection_matrix_local.json` (schema `detection-matrix-v2`). A6 is split into:
- A6a, unauthorized re-key with the trust anchor pinned;
- A6b, reset and republish with the legitimate key;
- A6c, a substituted key accepted by the verifier, applied to all backends.

See `docs/20_blockchain_evaluation.md` §2.
