// Provenance backends compared under ONE attack harness (docs/05 §5). Synthetic records only.
// Each backend: publish(records) -> state; latestFor(state, slide) -> {record, receipt}; verify(state, slide, served, knowledge).
// `knowledge` = what the verifier holds INDEPENDENTLY of the publisher's storage (trust anchors, detection matrix v2):
//   K0: the pinned publisher identity only: B1 nothing (unsigned); B2 { publisherKey }; B3 { allowedSigners } (a file held by the
//       verifier, never the repository's own config); B4 chainId + contract address + pinned registrar address(es).
//   K1: K0 plus { checkpoint }, a receipt/head obtained before the attack.
import { generateKeyPairSync, sign, verify as edVerify } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync, readFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { canonicalize, recordHash, sha256Hex } from "../lib/canonical.js";

const key = (r) => `${r.lecture}:${r.slide}`;

// ---------------------------------------------------------------- B1: unsigned hash manifest
export const unsignedManifest = {
  name: "B1_unsigned_hash_manifest",
  publish(records) {
    const files = {}; const manifest = {};
    for (const r of records) { const p = `${key(r)}@v${r.version}`; files[p] = canonicalize(r); manifest[p] = recordHash(r); }
    return { files, manifest };
  },
  head(state, slide) {
    const vs = Object.keys(state.manifest).filter((p) => p.startsWith(slide + "@")).sort((a, b) => +a.split("@v")[1] - +b.split("@v")[1]);
    return vs.at(-1);
  },
  verify(state, slide, knowledge) {
    const p = this.head(state, slide);
    if (!p || !(p in state.files)) return { ok: false, why: "missing" };
    if (sha256Hex(Buffer.from(state.files[p])) !== state.manifest[p]) return { ok: false, why: "hash_mismatch" };
    if (knowledge.checkpoint && knowledge.checkpoint[slide] && knowledge.checkpoint[slide] !== state.manifest[p] &&
        !Object.values(state.manifest).includes(knowledge.checkpoint[slide])) return { ok: false, why: "checkpoint_missing" };
    if (knowledge.checkpoint && knowledge.checkpoint.__heads && knowledge.checkpoint.__heads[slide] &&
        knowledge.checkpoint.__heads[slide] !== p && +knowledge.checkpoint.__heads[slide].split("@v")[1] > +p.split("@v")[1])
      return { ok: false, why: "rollback_vs_checkpoint" };
    return { ok: true };
  },
  checkpoint(state) {
    const heads = {}; for (const p of Object.keys(state.manifest)) { const s = p.split("@")[0]; if (!heads[s] || +p.split("@v")[1] > +heads[s].split("@v")[1]) heads[s] = p; }
    const cp = { __heads: heads }; for (const s in heads) cp[s] = state.manifest[heads[s]];
    return cp;
  },
};

// ---------------------------------------------------------------- B2: signed, hash-chained append-only log (Ed25519)
export function makeSignedLog() {
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  const signEntry = (body, pk = privateKey) => sign(null, Buffer.from(canonicalize(body)), pk).toString("base64");
  return {
    name: "B2_signed_hash_chained_log",
    publicKey,
    privateKey,
    signEntry,
    publish(records, pk = privateKey) {
      const entries = []; let prev = "0x" + "00".repeat(32); const store = {};
      for (const r of records) {
        const body = { seq: entries.length, slide: key(r), version: r.version, recordHash: recordHash(r), prev };
        const entry = { body, sig: signEntry(body, pk) };
        entries.push(entry); prev = sha256Hex(Buffer.from(canonicalize(entry)));
        store[`${key(r)}@v${r.version}`] = canonicalize(r);
      }
      return { entries, store };
    },
    verify(state, slide, knowledge) {
      let prev = "0x" + "00".repeat(32);
      for (const e of state.entries) {
        if (e.body.prev !== prev) return { ok: false, why: "chain_break" };
        if (!edVerify(null, Buffer.from(canonicalize(e.body)), knowledge.publisherKey, Buffer.from(e.sig, "base64")))
          return { ok: false, why: "bad_signature" };
        prev = sha256Hex(Buffer.from(canonicalize(e)));
      }
      const mine = state.entries.filter((e) => e.body.slide === slide);
      const head = mine.at(-1);
      if (!head) return { ok: false, why: "missing" };
      const bytes = state.store[`${slide}@v${head.body.version}`];
      if (!bytes || sha256Hex(Buffer.from(bytes)) !== head.body.recordHash) return { ok: false, why: "hash_mismatch" };
      if (knowledge.checkpoint) {  // consistency: the checkpointed log prefix must still be a prefix
        const { length, headHash } = knowledge.checkpoint;
        if (state.entries.length < length) return { ok: false, why: "truncated_vs_checkpoint" };
        const h = length === 0 ? "0x" + "00".repeat(32) : sha256Hex(Buffer.from(canonicalize(state.entries[length - 1])));
        if (h !== headHash) return { ok: false, why: "fork_vs_checkpoint" };
      }
      return { ok: true };
    },
    checkpoint(state) {
      const n = state.entries.length;
      return { length: n, headHash: sha256Hex(Buffer.from(canonicalize(state.entries[n - 1]))) };
    },
  };
}

// ---------------------------------------------------------------- B3: SSH-signed Git commits (content-addressed history)
export function makeSignedGit() {
  const dir = mkdtempSync(join(tmpdir(), "sc-git-baseline-"));
  const keyFile = join(dir, "signing_key");
  execFileSync("ssh-keygen", ["-q", "-t", "ed25519", "-N", "", "-C", "synthetic-registrar", "-f", keyFile]);
  const pub = readFileSync(keyFile + ".pub", "utf8").trim();
  const allowed = join(dir, "allowed_signers");  // the verifier's pinned copy of the publisher identity
  writeFileSync(allowed, `registrar@synthetic ${pub}\n`);
  const git = (repo, ...args) => execFileSync("git", ["-C", repo, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
  const init = (repo, signingKey) => {
    mkdirSync(repo, { recursive: true });
    execFileSync("git", ["init", "-q", "-b", "main", repo]);
    for (const [k, v] of [["user.name", "synthetic"], ["user.email", "registrar@synthetic"], ["gpg.format", "ssh"],
      ["user.signingkey", signingKey], ["commit.gpgsign", "true"], ["gpg.ssh.allowedSignersFile", allowed]]) git(repo, "config", k, v);
  };
  return {
    name: "B3_ssh_signed_git",
    dir, keyFile, allowedSigners: allowed, init, git,
    publish(records, signingKey = keyFile, repo = join(dir, "repo-" + Math.random().toString(36).slice(2))) {
      init(repo, signingKey);
      for (const r of records) {
        const p = join(repo, `L${r.lecture}_S${r.slide}.json`);
        writeFileSync(p, canonicalize(r));
        git(repo, "add", "-A");
        git(repo, "commit", "-q", "-m", `${key(r)} v${r.version}`);
      }
      return { repo };
    },
    verify(state, slide, knowledge) {
      // Signatures are checked against the verifier's allowed-signers file; the repository's gpg.ssh.allowedSignersFile is
      // publisher-controlled and is overridden (detection matrix v1 trusted it, which let A6 swap the trust anchor).
      if (!knowledge.allowedSigners) throw new Error("B3 verify needs the verifier's pinned allowedSigners file");
      const revs = git(state.repo, "rev-list", "HEAD").split("\n");
      for (const c of revs) {
        try { git(state.repo, "-c", `gpg.ssh.allowedSignersFile=${knowledge.allowedSigners}`, "verify-commit", c); }
        catch { return { ok: false, why: "bad_signature" }; }
      }
      try { git(state.repo, "fsck", "--strict", "--no-progress"); } catch { return { ok: false, why: "object_corruption" }; }
      const [L, S] = slide.split(":");
      const dirty = git(state.repo, "status", "--porcelain");
      if (dirty) return { ok: false, why: "worktree_differs_from_signed_commit" };
      try { readFileSync(join(state.repo, `L${L}_S${S}.json`)); } catch { return { ok: false, why: "missing" }; }
      if (knowledge.checkpoint) {
        try { git(state.repo, "merge-base", "--is-ancestor", knowledge.checkpoint, "HEAD"); } catch { return { ok: false, why: "fork_or_rollback_vs_checkpoint" }; }
      }
      return { ok: true };
    },
    checkpoint(state) { return git(state.repo, "rev-parse", "HEAD"); },
  };
}
