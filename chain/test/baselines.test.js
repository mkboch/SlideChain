// Common attack harness across provenance backends (docs/05 §5). LOCAL ONLY; synthetic records.
// Writes ../results/baselines/detection_matrix_local.json (detection-matrix-v2). Outcomes are measured, not assumed:
// each cell runs the attack and then the backend's own verifier.
// v2 (supersedes v1 at 90d4976, kept in results/baselines/superseded/): every verifier keeps its OWN pinned trust anchor
// (TRUST_ANCHORS below); no attack may change what the verifier independently trusts, except A6c, which models that failure
// explicitly and is applied to every backend alike.
import { describe, it, after } from "node:test";
import assert from "node:assert/strict";
import { writeFileSync, mkdirSync, writeFileSync as wf, rmSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { generateKeyPairSync } from "node:crypto";
import { execFileSync } from "node:child_process";
import { network } from "hardhat";
import { unsignedManifest, makeSignedLog, makeSignedGit } from "../baselines/backends.js";
import { canonicalize, recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";

const SLIDE = "1:1";
const v1 = syntheticRecord(1, 1, 1), v2 = syntheticRecord(1, 1, 2);
const other = syntheticRecord(2, 1, 1);
const edited = (r) => ({ ...structuredClone(r), concepts: [{ term: "tampered", category: "physics" }] });
const ATTACKS = ["A1_edit_record", "A2_serve_old_version_as_latest", "A3_forge_index_entry", "A4_drop_latest_version",
  "A5_insider_rewrite_with_valid_key", "A5b_insider_appends_malicious_version",
  "A6a_unauthorized_rekey_and_republish", "A6b_reset_and_republish_with_legitimate_key", "A6c_substituted_key_accepted_by_verifier",
  "A7_incorrect_record_at_publication", "A8_delete_offchain_content"];
// A6a: the operator (who does NOT hold the legitimate signing/registrar key) wipes history and republishes altered records under a
//      new key; the verifier keeps its pinned identity.
// A6b: the operator or an insider HOLDING the legitimate key (misuse or compromise) wipes history and republishes altered records.
// A6c: as A6a, but the verifier is persuaded out-of-band to trust the new key/registrar (no pinning; this was v1's "A6").
const TRUST_ANCHORS = {
  B1_unsigned_hash_manifest: { K0: "nothing beyond the storage location (unsigned)", K1: "K0 + checkpoint: manifest hash and version of each head" },
  B2_signed_hash_chained_log: { K0: "pinned Ed25519 publisher public key", K1: "K0 + checkpoint: log length and hash of the last entry" },
  B3_ssh_signed_git: { K0: "verifier-held allowed_signers file with the publisher's SSH key (the repository's own config is ignored)",
    K1: "K0 + checkpoint: commit id of HEAD" },
  B4_versioned_registry_private_local_chain: { K0: "pinned chainId + contract address + registrar address; state read from the operator's RPC node",
    K1: "K0 + receipts: (versionKey, recordHash) of the latest version" },
};
// A7: the legitimate key holder publishes a semantically wrong v2 from the start (checkpoint taken after publication).
// A8: the latest record's bytes are deleted from storage while the index/log/chain entry remains.
const pubV2 = (a) => (a === "A7_incorrect_record_at_publication" ? edited(v2) : v2);
const initial = (a) => [v1, pubV2(a), other];
const v3bad = syntheticRecord(1, 1, 3, { concepts: [{ term: "injected", category: "physics" }] });
const matrix = {};
const put = (backend, attack, k, res) => { ((matrix[backend] ??= {})[attack] ??= {})[k] =
  res.prevented ? `PREVENTED(${res.prevented})` : res.ok ? "NOT_DETECTED" : `DETECTED(${res.why})`; };

describe("attack harness: same attacks, same verifier knowledge levels", async () => {
  it("B1 unsigned manifest (attacker controls storage incl. manifest)", () => {
    const B = unsignedManifest;
    for (const a of ATTACKS) {
      const st = B.publish(initial(a)); const cp = B.checkpoint(st);
      const p1 = `${SLIDE}@v1`, p2 = `${SLIDE}@v2`;
      if (a === "A1_edit_record") { st.files[p2] = canonicalize(edited(v2)); st.manifest[p2] = sha256Hex(Buffer.from(st.files[p2])); }
      if (a === "A2_serve_old_version_as_latest" || a === "A4_drop_latest_version") { delete st.files[p2]; delete st.manifest[p2]; }
      if (a === "A3_forge_index_entry") { st.manifest[p2] = recordHash(edited(v2)); st.files[p2] = canonicalize(edited(v2)); }
      if (a === "A5_insider_rewrite_with_valid_key" || a.startsWith("A6")) {  // unsigned: the re-key variants are identical
        const s2 = B.publish([v1, edited(v2), other]); st.files = s2.files; st.manifest = s2.manifest; }
      if (a === "A5b_insider_appends_malicious_version") { const s2 = B.publish([v1, v2, other, v3bad]); st.files = s2.files; st.manifest = s2.manifest; }
      if (a === "A8_delete_offchain_content") delete st.files[p2];
      put(B.name, a, "K0_publisher_only", B.verify(st, SLIDE, {}));
      put(B.name, a, "K1_with_prior_checkpoint", B.verify(st, SLIDE, { checkpoint: cp }));
    }
  });

  it("B2 signed hash-chained log (Ed25519)", () => {
    const B = makeSignedLog();
    for (const a of ATTACKS) {
      const st = B.publish(initial(a)); const cp = B.checkpoint(st);
      const kn = { publisherKey: B.publicKey };
      if (a === "A1_edit_record") st.store[`${SLIDE}@v2`] = canonicalize(edited(v2));
      if (a === "A2_serve_old_version_as_latest" || a === "A4_drop_latest_version") {
        // competent attacker truncates the log tail at v2 (no re-linking needed, so no key needed)
        st.entries = st.entries.slice(0, st.entries.findIndex((e) => e.body.slide === SLIDE && e.body.version === 2));
      }
      if (a === "A3_forge_index_entry") { st.entries[1] = { ...st.entries[1], body: { ...st.entries[1].body, recordHash: recordHash(edited(v2)) } };
        st.store[`${SLIDE}@v2`] = canonicalize(edited(v2)); }
      if (a === "A5_insider_rewrite_with_valid_key") { const s2 = B.publish([v1, edited(v2), other]); st.entries = s2.entries; st.store = s2.store; }
      if (a === "A5b_insider_appends_malicious_version") { const s2 = B.publish([v1, v2, other, v3bad]); st.entries = s2.entries; st.store = s2.store; }
      if (a === "A8_delete_offchain_content") delete st.store[`${SLIDE}@v2`];
      if (a === "A6a_unauthorized_rekey_and_republish" || a === "A6c_substituted_key_accepted_by_verifier") {
        const { privateKey, publicKey } = generateKeyPairSync("ed25519"); // operator without the key re-keys and republishes
        const s2 = B.publish([v1, edited(v2), other], privateKey); st.entries = s2.entries; st.store = s2.store;
        if (a === "A6c_substituted_key_accepted_by_verifier") kn.publisherKey = publicKey; // verifier accepts the new key
      }
      if (a === "A6b_reset_and_republish_with_legitimate_key") {
        const s2 = B.publish([v1, edited(v2), other]); st.entries = s2.entries; st.store = s2.store;
      }
      put(B.name, a, "K0_publisher_only", B.verify(st, SLIDE, kn));
      put(B.name, a, "K1_with_prior_checkpoint", B.verify(st, SLIDE, { ...kn, checkpoint: cp }));
    }
  });

  it("B3 SSH-signed git (content-addressed history)", () => {
    const B = makeSignedGit();
    try {
      for (const a of ATTACKS) {
        const st = B.publish(initial(a)); const cp = B.checkpoint(st);
        const f = join(st.repo, "L1_S1.json");
        if (a === "A1_edit_record") wf(f, canonicalize(edited(v2)));
        if (a === "A2_serve_old_version_as_latest" || a === "A4_drop_latest_version") {
          // attacker without key resets branch to before v2 (drops commits after it, re-commit 'other' would need key)
          const c = B.git(st.repo, "rev-list", "--reverse", "HEAD").split("\n")[0];
          B.git(st.repo, "reset", "-q", "--hard", c);
        }
        if (a === "A3_forge_index_entry") { // unsigned commit rewriting v2 content
          wf(f, canonicalize(edited(v2))); B.git(st.repo, "-c", "commit.gpgsign=false", "commit", "-q", "-am", "forged");
        }
        if (a === "A5_insider_rewrite_with_valid_key") {
          const s2 = B.publish([v1, edited(v2), other]); rmSync(st.repo, { recursive: true }); st.repo = s2.repo;
        }
        if (a === "A5b_insider_appends_malicious_version") {
          wf(f, canonicalize(v3bad)); B.git(st.repo, "commit", "-q", "-am", "1:1 v3");
        }
        if (a === "A8_delete_offchain_content") rmSync(f);  // working copy only; the object store (and clones) still hold it
        const kn = { allowedSigners: B.allowedSigners };
        if (a === "A6a_unauthorized_rekey_and_republish" || a === "A6c_substituted_key_accepted_by_verifier") {
          const k2 = join(B.dir, "rekey_" + Math.random().toString(36).slice(2));
          execFileSync("ssh-keygen", ["-q", "-t", "ed25519", "-N", "", "-f", k2]);
          const s2 = B.publish([v1, edited(v2), other], k2);
          // the operator also points the repository's own allowed-signers config at the new key (ignored by the verifier)
          const allowed = join(B.dir, "allowed_" + Math.random().toString(36).slice(2));
          writeFileSync(allowed, `registrar@synthetic ${readFileSync(k2 + ".pub", "utf8").trim()}\n`);
          B.git(s2.repo, "config", "gpg.ssh.allowedSignersFile", allowed);
          if (a === "A6c_substituted_key_accepted_by_verifier") kn.allowedSigners = allowed; // verifier accepts the new key
          rmSync(st.repo, { recursive: true }); st.repo = s2.repo;
        }
        if (a === "A6b_reset_and_republish_with_legitimate_key") {
          const s2 = B.publish([v1, edited(v2), other]); rmSync(st.repo, { recursive: true }); st.repo = s2.repo;
        }
        put(B.name, a, "K0_publisher_only", B.verify(st, SLIDE, kn));
        put(B.name, a, "K1_with_prior_checkpoint", B.verify(st, SLIDE, { ...kn, checkpoint: cp }));
      }
    } finally { rmSync(B.dir, { recursive: true, force: true }); }
  });

  it("B4 versioned registry on a PRIVATE single-operator Hardhat chain (off-chain records)", async () => {
    const name = "B4_versioned_registry_private_local_chain";
    for (const a of ATTACKS) {
      const conn = await network.connect();
      const { viem } = conn;
      const [owner, registrar, outsider] = await viem.getWalletClients();
      const pc = await viem.getPublicClient();
      let c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
      const S = slideKey("synthetic", 1, 1);
      const d = { inputsDigest: sha256Hex("i"), modelDigest: sha256Hex("m"), promptDigest: sha256Hex("p"), codeDigest: sha256Hex("c") };
      const R = (parent, r) => ({ slideKey: S, parentKey: parent, recordHash: recordHash(r), ...d, kind: parent === ZERO32 ? 0 : 1,
        uri: "file:///synthetic" });
      const K = (parent, r) => versionKeyOf(R(parent, r));
      const reg = async (contract, parent, r) => pc.waitForTransactionReceipt({ hash: await contract.write.register([R(parent, r)],
        { account: registrar.account }) });
      await reg(c, ZERO32, v1);
      const k1 = K(ZERO32, v1);
      await reg(c, k1, pubV2(a));
      const k2 = K(k1, pubV2(a));
      const cp = { versionKey: k2, recordHash: recordHash(pubV2(a)) };    // receipt held by K1 verifier
      let served = { versionKey: k2, bytes: canonicalize(pubV2(a)) };      // off-chain store content
      if (a === "A1_edit_record") served.bytes = canonicalize(edited(v2));
      if (a === "A2_serve_old_version_as_latest") served = { versionKey: k1, bytes: canonicalize(v1) };
      if (a === "A3_forge_index_entry") served = { versionKey: K(k1, edited(v2)), bytes: canonicalize(edited(v2)) };
      if (a === "A4_drop_latest_version" || a === "A8_delete_offchain_content") served = { versionKey: k2, bytes: null };
      if (a === "A5_insider_rewrite_with_valid_key") { // rewriting v2 in place is impossible: try it, record the revert
        const err = await reg(c, k1, edited(v2)).catch((e) => e);
        assert.match(String(err), /StaleParent/);
        for (const k of ["K0_publisher_only", "K1_with_prior_checkpoint"]) put(name, a, k, { prevented: "StaleParent_revert" });
        continue;
      }
      if (a === "A5b_insider_appends_malicious_version") {
        await reg(c, k2, v3bad);
        served = { versionKey: K(k2, v3bad), bytes: canonicalize(v3bad) };
      }
      // K0 trust anchor: chainId + contract address + registrar address (the analogue of B2/B3's pinned public key)
      const pinned = { chainId: await pc.getChainId(), address: c.address.toLowerCase(), registrars: new Set([registrar.account.address.toLowerCase()]) };
      if (a.startsWith("A6")) {  // operator restarts the private chain, redeploys (same deployer => same address), re-registers altered history
        const conn2 = await network.connect(); const v2c = await conn2.viem;
        const [, reg2, outsider2] = await v2c.getWalletClients(); const pc2 = await v2c.getPublicClient();
        // A6b: the legitimate registrar key re-registers; A6a/A6c: the operator lacks it and allowlists another account
        const who = a === "A6b_reset_and_republish_with_legitimate_key" ? reg2 : outsider2;
        c = await v2c.deployContract("VersionedProvenanceRegistry", [[who.account.address]]);
        assert.equal(c.address.toLowerCase(), pinned.address);  // the replacement reproduces the pinned address ...
        assert.equal(await pc2.getChainId(), pinned.chainId);    // ... and chainId
        for (const [parent, r] of [[ZERO32, v1], [k1, edited(v2)]]) await pc2.waitForTransactionReceipt({ hash: await c.write.register([
          R(parent, r)], { account: who.account }) });
        served = { versionKey: K(k1, edited(v2)), bytes: canonicalize(edited(v2)) };
        if (a === "A6c_substituted_key_accepted_by_verifier") pinned.registrars.add(outsider.account.address.toLowerCase());
      }
      const verifyK = async (checkpoint) => {
        if (served.bytes === null) return { ok: false, why: "content_unavailable" };
        const h = sha256Hex(Buffer.from(served.bytes));
        if (!(await c.read.verify([served.versionKey, h]))) return { ok: false, why: "hash_not_committed" };
        // every version of the subject must come from a pinned registrar (the analogue of B2/B3 checking every signature)
        const n = await c.read.versionCount([S]);
        for (let i = 0n; i < n; i++) {
          const v = await c.read.getVersion([await c.read.versionAt([S, i])]);
          if (!pinned.registrars.has(v.registrar.toLowerCase())) return { ok: false, why: "registrar_not_pinned" };
        }
        if ((await c.read.head([S])) !== served.versionKey) return { ok: false, why: "not_current_head" };
        if (checkpoint && !(await c.read.verify([checkpoint.versionKey, checkpoint.recordHash]))) return { ok: false, why: "receipt_missing" };
        return { ok: true };
      };
      put(name, a, "K0_publisher_only", await verifyK(null));
      put(name, a, "K1_with_prior_checkpoint", await verifyK(cp));
    }
  });

  after(() => {
    const out = join(import.meta.dirname, "..", "..", "results", "baselines");
    mkdirSync(out, { recursive: true });
    const doc = { schema: "detection-matrix-v2", supersedes: "results/baselines/superseded/detection_matrix_local_v1_90d4976.json",
      generated_utc: new Date().toISOString(), trust_anchors: TRUST_ANCHORS,
      attack_notes: { A6a: "operator without the legitimate key re-keys and republishes altered history; verifier keeps pinned identity",
        A6b: "operator/insider with the legitimate key (misuse or compromise) wipes and republishes altered history",
        A6c: "as A6a, but the verifier accepts the substituted key/registrar out-of-band (no pinning); v1's A6 measured this for B2/B3 only" },
      scope: "LOCAL ONLY: private Hardhat EDR chain, local git, in-memory logs; synthetic records",
      attacker_model: "competent: storage attacker updates any unsigned metadata; insider holds valid signing/registrar key; operator controls infrastructure",
      knowledge_levels: { K0_publisher_only: "verifier holds only the pinned publisher identity (see trust_anchors)",
        K1_with_prior_checkpoint: "verifier additionally holds a receipt/checkpoint obtained before the attack" },
      not_tested: "independently operated public chain or external transparency log/timestamp (requires approval; see docs/07)", matrix };
    writeFileSync(join(out, "detection_matrix_local.json"), JSON.stringify(doc, null, 1));
    console.log(JSON.stringify(matrix, null, 1));
    assert.ok(Object.keys(matrix).length === 4);
    // trust-anchor regression: a pinned identity must catch an unauthorized re-key at K0 in every signed backend
    for (const b of ["B2_signed_hash_chained_log", "B3_ssh_signed_git", "B4_versioned_registry_private_local_chain"]) {
      assert.match(matrix[b].A6a_unauthorized_rekey_and_republish.K0_publisher_only, /^DETECTED/, b);
      assert.match(matrix[b].A6c_substituted_key_accepted_by_verifier.K1_with_prior_checkpoint, /^DETECTED/, b);
    }
  });
});
