// B5: witnessed Merkle transparency log under the SAME attack harness as detection-matrix-v2 (chain/test/baselines.test.js).
// LOCAL ONLY; synthetic records (identical generators). Log: Tessera v1.0.4 (POSIX, C2SP tlog-tiles, RFC 6962), checkpoints signed by
// the log key (C2SP signed-note). Witness: litewitness (filippo.io/torchwood v0.10.0, C2SP tlog-witness), its own Ed25519 key in its
// own ssh-agent, its own database, on 127.0.0.1. Verifier: tlog/bin/sctlog verify (independent of the appender).
//
// IDENTITIES (recorded in the output): log operator = signer = this harness process; witness = a separate process with a separate
// key but run by the SAME person on the SAME host. It is therefore NOT an independent witness. The K_witness column states what a
// verifier that pins a witness key would observe IF that witness were independently operated; it is a hypothetical security
// assumption, not a measured external trust property.
//
// Knowledge levels (same names as v2): K0 = pinned log verifier key; K1 = K0 + a checkpoint held from before the attack;
// K_witness_hypothetical = K0 + pinned witness cosignature key + freshness bound (no prior checkpoint).
// Scopes: B5 (the log is served by its operator, as B4's chain is; the storage attacker controls the record store only);
//         B5s (the storage attacker also controls the log's static files, as B2/B3's logs live in storage).
// Writes results/tlog/detection_matrix_tlog.json. Run: node bench/tlog_matrix.js
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, cpSync, existsSync, readdirSync, unlinkSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { setTimeout as sleep } from "node:timers/promises";
import { canonicalize, recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";

const ROOT = join(import.meta.dirname, "..", "..");
const BIN = join(ROOT, "tlog", "bin");
const WORK = join(ROOT, "results", "tlog", "runs", "matrix_" + new Date().toISOString().replace(/[:.]/g, "-"));
const OUT = join(ROOT, "results", "tlog");
mkdirSync(WORK, { recursive: true });

// ---- identical records and attacks to chain/test/baselines.test.js
const v1 = syntheticRecord(1, 1, 1), v2 = syntheticRecord(1, 1, 2), other = syntheticRecord(2, 1, 1);
const edited = (r) => ({ ...structuredClone(r), concepts: [{ term: "tampered", category: "physics" }] });
const v3bad = syntheticRecord(1, 1, 3, { concepts: [{ term: "injected", category: "physics" }] });
const ATTACKS = ["A1_edit_record", "A2_serve_old_version_as_latest", "A3_forge_index_entry", "A4_drop_latest_version",
  "A5_insider_rewrite_with_valid_key", "A5b_insider_appends_malicious_version",
  "A6a_unauthorized_rekey_and_republish", "A6b_reset_and_republish_with_legitimate_key", "A6c_substituted_key_accepted_by_verifier",
  "A7_incorrect_record_at_publication", "A8_delete_offchain_content"];
const pubV2 = (a) => (a === "A7_incorrect_record_at_publication" ? edited(v2) : v2);
const S1 = slideKey("synthetic", 1, 1), S2 = slideKey("synthetic", 2, 1);
const D = { inputsDigest: sha256Hex("i"), modelDigest: sha256Hex("m"), promptDigest: sha256Hex("p"), codeDigest: sha256Hex("c") };
const fname = (r) => `L${r.lecture}_S${r.slide}_v${r.version}_${recordHash(r).slice(2, 10)}.json`;
const leafOf = (S, parent, r) => { const g = { slideKey: S, parentKey: parent, recordHash: recordHash(r), ...D, kind: parent === ZERO32 ? 0 : 1, uri: `store://${fname(r)}` };
  return { ...g, versionKey: versionKeyOf(g), schema: "slidechain-tlog-leaf-v1" }; };

const run = (cmd, args, opts = {}) => execFileSync(cmd, args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], ...opts });
const sctlog = (...a) => run(join(BIN, "sctlog"), a);

// ---- witness: own key, own ssh-agent, own database (separate process; same operator => NOT independent)
const W = join(WORK, "witness");
mkdirSync(W, { recursive: true });
run("ssh-keygen", ["-q", "-t", "ed25519", "-N", "", "-C", "slidechain-witness-hypothetical", "-f", join(W, "witness_key")]);
const sockDir = mkdtempSync(join(tmpdir(), "scw-"));                     // unix socket paths are limited to ~104 bytes
const sock = join(sockDir, "a.sock");
const agentOut = run("ssh-agent", ["-a", sock]);
const agentPid = Number(/SSH_AGENT_PID=(\d+)/.exec(agentOut)[1]);
run("ssh-add", ["-q", join(W, "witness_key")], { env: { ...process.env, SSH_AUTH_SOCK: sock } });
const fp = run("ssh-keygen", ["-lf", join(W, "witness_key.pub"), "-E", "sha256"]).split(" ")[1];
const PORT = 17380 + Math.floor(Math.random() * 1000);
const WNAME = "slidechain.local/witness-hypothetical";
const wit = spawn(join(BIN, "litewitness"), ["-db", join(W, "litewitness.db"), "-name", WNAME, "-key", fp, "-ssh-agent", sock,
  "-listen", `127.0.0.1:${PORT}`], { stdio: ["ignore", "pipe", "pipe"] });
let witLog = "";
wit.stderr.on("data", (d) => { witLog += d; });
wit.stdout.on("data", (d) => { witLog += d; });
let WVKEY = null;
for (let i = 0; i < 100 && !WVKEY; i++) { await sleep(100); WVKEY = /vkey=(\S+)/.exec(witLog)?.[1] ?? null; }
if (!WVKEY) throw new Error("witness did not start: " + witLog.slice(0, 500));
const cleanup = () => { try { wit.kill(); } catch {} try { process.kill(agentPid); } catch {} try { rmSync(sockDir, { recursive: true, force: true }); } catch {} };
process.on("exit", cleanup);
const policyFile = join(W, "policy.txt");
writeFileSync(policyFile, `witness W1 ${WVKEY} http://127.0.0.1:${PORT}\nquorum W1\n`);
const wctl = (...a) => run(join(BIN, "witnessctl"), [a[0], "-db", join(W, "litewitness.db"), ...a.slice(1)]);

function newLog(dir, origin) {
  mkdirSync(dir, { recursive: true });
  sctlog("keygen", "-origin", origin, "-priv", join(dir, "log.key"), "-pub", join(dir, "log.vkey"));
  return readFileSync(join(dir, "log.vkey"), "utf8").trim();
}
function append(dir, logdir, leaves, { failOpen = false, policy = true, keyFile = join(dir, "log.key"), tag = "a" } = {}) {
  const lf = join(dir, `leaves_${tag}.jsonl`);
  writeFileSync(lf, leaves.map((l) => canonicalize(l)).join("\n") + "\n");
  const args = ["append", "-log", logdir, "-priv", keyFile, "-leaves", lf, "-mode", "each", "-cpdir", join(dir, "cps"), "-out", join(dir, `append_${tag}.json`)];
  if (policy) args.push("-policy", policyFile);
  if (failOpen) args.push("-fail-open");
  try { sctlog(...args); return { ok: true, report: JSON.parse(readFileSync(join(dir, `append_${tag}.json`), "utf8")) }; }
  catch (e) { return { ok: false, error: String(e.stderr || e.message).trim().split("\n").slice(-1)[0].slice(0, 300) }; }
}
function verify(dir, logdir, store, vkey, { prior = null, witness = false, maxAge = null, served = null, inventory = null } = {}) {
  const out = join(dir, `verify_${Math.random().toString(36).slice(2)}.json`);
  const args = ["verify", "-log", logdir, "-log-vkey", vkey, "-store", store, "-out", out];
  if (prior) args.push("-prior", prior);
  if (witness) args.push("-witness-vkey", WVKEY, ...(maxAge ? ["-max-age", `${maxAge}s`] : []));
  if (served) { const sf = join(dir, "served.json"); writeFileSync(sf, JSON.stringify(served)); args.push("-served", sf); }
  if (inventory) { const inf = join(dir, "inventory.json"); writeFileSync(inf, JSON.stringify(inventory)); args.push("-inventory", inf); }
  sctlog(...args);
  return JSON.parse(readFileSync(out, "utf8"));
}
const cell = (rep) => (rep.ok ? "NOT_DETECTED" : `DETECTED(${[...new Set(rep.findings.map((f) => f.type))].join("+")})`);

const matrix = { B5_witnessed_transparency_log: {}, B5s_transparency_log_files_in_attacker_storage: {} };
const witnessEvents = {};
const K = ["K0_publisher_only", "K1_with_prior_checkpoint", "K_witness_hypothetical"];

for (const a of ATTACKS) for (const scope of Object.keys(matrix)) {
  const storageScope = scope.startsWith("B5s");
  if (storageScope && !["A2_serve_old_version_as_latest", "A3_forge_index_entry", "A4_drop_latest_version"].includes(a)) continue;
  const dir = join(WORK, scope.slice(0, 3), a), logdir = join(dir, "log"), store = join(dir, "store");
  const origin = `slidechain.local/tlog-matrix/${scope.slice(0, 3)}/${a}`;
  rmSync(dir, { recursive: true, force: true }); mkdirSync(store, { recursive: true });
  const vkey = newLog(dir, origin);
  wctl("add-log", "-origin", origin); wctl("add-key", "-origin", origin, "-key", vkey);
  const l1 = leafOf(S1, ZERO32, v1), l2 = leafOf(S1, l1.versionKey, pubV2(a)), lo = leafOf(S2, ZERO32, other);
  for (const r of [v1, pubV2(a), other]) writeFileSync(join(store, fname(r)), canonicalize(r));
  const p1 = append(dir, logdir, [l1], { tag: "1" });
  cpSync(logdir, join(dir, "snap_after_v1"), { recursive: true });           // what a storage attacker could have kept
  await sleep(3000);                                                         // v1's cosignature is >= 3 s older than v2's
  const p2 = append(dir, logdir, [l2, lo], { tag: "2" });
  if (!p1.ok || !p2.ok) throw new Error(`${a}: honest publication failed: ${p1.error ?? ""} ${p2.error ?? ""}`);
  cpSync(join(logdir, "checkpoint"), join(dir, "prior_checkpoint.txt"));      // K1 receipt
  const honest = verify(dir, logdir, store, vkey, { witness: true, prior: join(dir, "prior_checkpoint.txt") });
  if (!honest.ok) throw new Error(`${a}: honest state does not verify: ${JSON.stringify(honest.findings)}`);
  const maxAge = Math.ceil(honest.witness_cosignature_age_s) + 2;              // freshness bound: newer than the honest head + 2 s
  let served = { slideKey: S1, versionKey: l2.versionKey, path: join(store, fname(pubV2(a))) };
  let verKey = vkey;
  const ev = witnessEvents[`${scope}/${a}`] = {};

  if (a === "A1_edit_record") writeFileSync(served.path, canonicalize(edited(v2)));
  if (a === "A2_serve_old_version_as_latest" || a === "A4_drop_latest_version") {
    if (storageScope) { rmSync(logdir, { recursive: true }); cpSync(join(dir, "snap_after_v1"), logdir, { recursive: true }); }
    served = { slideKey: S1, versionKey: l1.versionKey, path: join(store, fname(v1)) };
    if (a === "A4_drop_latest_version") {
      unlinkSync(join(store, fname(v2)));
      if (!storageScope) served = { slideKey: S1, versionKey: l2.versionKey, path: "" };   // B4-like: the latest version's content is gone
    }
  }
  if (a === "A3_forge_index_entry") {
    const e = edited(v2); writeFileSync(join(store, fname(e)), canonicalize(e));
    const forged = leafOf(S1, l1.versionKey, e);
    served = { slideKey: S1, versionKey: forged.versionKey, path: join(store, fname(e)) };
    if (storageScope) {   // rewrite v2's leaf inside every entry bundle that holds it (tiles and checkpoint untouched; no key needed)
      const from = canonicalize(l2), to = canonicalize(forged);
      const ed = join(logdir, "tile", "entries");
      let rewritten = 0;
      for (const f of readdirSync(ed, { recursive: true, withFileTypes: true }).filter((d) => d.isFile())) {
        const p = join(f.parentPath, f.name), b = readFileSync(p), parts = [];   // tlog-tiles bundle: uint16 length || entry, repeated
        for (let i = 0; i < b.length;) { const n = b.readUInt16BE(i); parts.push(b.subarray(i + 2, i + 2 + n)); i += 2 + n; }
        if (!parts.some((x) => x.toString() === from)) continue;
        const enc = (x) => { const h = Buffer.alloc(2); h.writeUInt16BE(x.length); return Buffer.concat([h, x]); };
        writeFileSync(p, Buffer.concat(parts.map((x) => enc(x.toString() === from ? Buffer.from(to) : x))));
        rewritten++;
      }
      ev.entry_bundles_rewritten = rewritten;
    }
  }
  if (a === "A5_insider_rewrite_with_valid_key" || a === "A6b_reset_and_republish_with_legitimate_key" ||
      a === "A6a_unauthorized_rekey_and_republish" || a === "A6c_substituted_key_accepted_by_verifier") {
    // operator wipes the log and republishes altered history (A5/A6b with the legitimate key; A6a/A6c with a new key, same origin name)
    const e = edited(v2); writeFileSync(join(store, fname(e)), canonicalize(e));
    rmSync(logdir, { recursive: true });
    let keyFile = join(dir, "log.key");
    if (a.startsWith("A6a") || a.startsWith("A6c")) {
      sctlog("keygen", "-origin", origin, "-priv", join(dir, "attacker.key"), "-pub", join(dir, "attacker.vkey"));
      keyFile = join(dir, "attacker.key");
      if (a.startsWith("A6c")) verKey = readFileSync(join(dir, "attacker.vkey"), "utf8").trim();   // verifier accepts the new log key
    }
    const f2 = leafOf(S1, l1.versionKey, e);
    const closed = append(dir, logdir, [l1, f2, lo], { keyFile, tag: "rewrite_failclosed" });
    ev.witness_on_rewrite_fail_closed = closed.ok ? "COSIGNED" : `REFUSED: ${closed.error}`;
    if (!closed.ok) { rmSync(logdir, { recursive: true, force: true }); const open = append(dir, logdir, [l1, f2, lo], { keyFile, failOpen: true, tag: "rewrite_failopen" });
      ev.republished_fail_open = open.ok; }
    served = { slideKey: S1, versionKey: f2.versionKey, path: join(store, fname(e)) };
  }
  if (a === "A5b_insider_appends_malicious_version") {
    writeFileSync(join(store, fname(v3bad)), canonicalize(v3bad));
    const l3 = leafOf(S1, l2.versionKey, v3bad);
    const r = append(dir, logdir, [l3], { tag: "3" });
    ev.witness_on_malicious_append = r.ok ? "COSIGNED (consistent append)" : `REFUSED: ${r.error}`;
    served = { slideKey: S1, versionKey: l3.versionKey, path: join(store, fname(v3bad)) };
  }
  if (a === "A8_delete_offchain_content") unlinkSync(served.path);

  const res = {
    K0_publisher_only: verify(dir, logdir, store, verKey, { served }),
    K1_with_prior_checkpoint: verify(dir, logdir, store, verKey, { served, prior: join(dir, "prior_checkpoint.txt") }),
    K_witness_hypothetical: verify(dir, logdir, store, verKey, { served, witness: true, maxAge }),
  };
  matrix[scope][a] = Object.fromEntries(K.map((k) => [k, cell(res[k])]));
  ev.freshness_bound_s = maxAge;
  console.log(scope.padEnd(46), a.padEnd(44), K.map((k) => matrix[scope][a][k]).join(" | "));
}

// ---- properties beyond A1-A8 (B5 operator scope)
const props = {};
{
  const dir = join(WORK, "props"), logdir = join(dir, "log"), store = join(dir, "store");
  const origin = "slidechain.local/tlog-matrix/properties";
  rmSync(dir, { recursive: true, force: true }); mkdirSync(store, { recursive: true });
  const vkey = newLog(dir, origin); wctl("add-log", "-origin", origin); wctl("add-key", "-origin", origin, "-key", vkey);
  const recs = Array.from({ length: 40 }, (_, i) => syntheticRecord(3, 1 + i, 1));
  for (const r of recs) writeFileSync(join(store, fname(r)), canonicalize(r));
  const leaves = recs.map((r) => leafOf(slideKey("synthetic", r.lecture, r.slide), ZERO32, r));
  append(dir, logdir, leaves.slice(0, 10), { tag: "p1" });
  cpSync(join(logdir, "checkpoint"), join(dir, "observer_cp.txt"));                 // an observer goes offline at size 10
  append(dir, logdir, leaves.slice(10), { tag: "p2" });
  const rec = verify(dir, logdir, store, vkey, { prior: join(dir, "observer_cp.txt"), witness: true });
  props.observer_recovery = { offline_at: 10, now: rec.size, consistency: rec.consistency_vs_prior, ok: rec.ok };
  // off-chain data availability failure: entry bundles temporarily unavailable, then restored
  const tiles = join(logdir, "tile", "entries"); cpSync(tiles, join(dir, "entries_backup"), { recursive: true }); rmSync(tiles, { recursive: true });
  const una = verify(dir, logdir, store, vkey, {});
  cpSync(join(dir, "entries_backup"), tiles, { recursive: true });
  const back = verify(dir, logdir, store, vkey, {});
  props.log_data_unavailable = { during: { ok: una.ok, complete: una.complete, findings: una.findings.map((f) => f.type) }, after_restore: { ok: back.ok, complete: back.complete } };
  // record-store availability failure (log intact)
  const victim = join(store, fname(recs[5])); const keep = readFileSync(victim); unlinkSync(victim);
  const miss = verify(dir, logdir, store, vkey, {}); writeFileSync(victim, keep);
  props.record_store_unavailable = { ok: miss.ok, complete: miss.complete, findings: miss.findings.map((f) => f.type) };
  // inventory / omitted entries: a verifier that holds the expected subject inventory
  const inv = Object.fromEntries(leaves.map((l) => [l.slideKey, 1])); inv[slideKey("synthetic", 9, 9)] = 1;
  const invRep = verify(dir, logdir, store, vkey, { inventory: inv });
  props.inventory_missing_subject = { ok: invRep.ok, complete: invRep.complete, findings: invRep.findings.map((f) => f.type) };
  // a checkpoint the witness refuses: the witness has seen size 40; a fork at size 40 must not be cosigned
  props.witness_state = wctl("list-logs").split("\n").filter((l) => l.includes("properties"));
}

const out = {
  schema: "detection-matrix-tlog-v1",
  generated_utc: new Date().toISOString(),
  implementation: { log: "github.com/transparency-dev/tessera v1.0.4 (POSIX driver; C2SP tlog-tiles; RFC 6962 hashing)",
    checkpoints: "C2SP signed-note (Ed25519), origin = log key name", witness: "filippo.io/torchwood v0.10.0 litewitness (C2SP tlog-witness, cosignature/v1)",
    verifier: "tlog/bin/sctlog verify (signature, cosignature + freshness, entries->root, per-leaf inclusion proofs from tiles, consistency proof vs prior checkpoint, subject version chains, content hashes, inventory)",
    toolchain: "go1.27.0 (auto-selected by module requirement; fetched via proxy.golang.org with checksum verification)" },
  identities: { log_operator: "this harness process (researcher account on the research server)", log_signer: "per-scenario Ed25519 key generated by the operator",
    witness: `${WNAME}: separate process, separate Ed25519 key in a dedicated ssh-agent, separate SQLite state, 127.0.0.1:${PORT}`,
    witness_independence: "NOT independent: same person, same host, same administrative domain. K_witness_hypothetical shows what a verifier pinning this witness would observe IF the witness were independently operated and honest; it is not measured external trust.",
    witness_vkey: WVKEY },
  trust_anchors: { K0_publisher_only: "pinned log verifier key (signed-note vkey)", K1_with_prior_checkpoint: "K0 + a log checkpoint (size, root) obtained before the attack",
    K_witness_hypothetical: "K0 + pinned witness cosignature key + freshness bound (cosignature no older than the honest head + 2 s); no prior checkpoint" },
  scopes: { B5_witnessed_transparency_log: "log served by its operator (as B4's chain state); the storage attacker controls the off-chain record store only",
    B5s_transparency_log_files_in_attacker_storage: "the storage attacker also controls the log's static files (as B2/B3); only A2-A4 differ and are run" },
  scope: "LOCAL ONLY; synthetic records identical to detection-matrix-v2",
  matrix, witness_events: witnessEvents, properties: props,
};
mkdirSync(OUT, { recursive: true });
writeFileSync(join(OUT, "detection_matrix_tlog.json"), JSON.stringify(out, null, 1));
console.log(JSON.stringify({ witness_events: witnessEvents, properties: props }, null, 1));
cleanup();
