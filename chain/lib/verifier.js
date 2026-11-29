// Independent verifier for VersionedProvenanceRegistry (v1.1). Needs only: an RPC client, pinned chain identity, the off-chain
// record store and any receipts the verifier holds. It trusts nothing served by the registrar's index.
// Every finding is reported; `ok` is true only if there are no findings. Byte integrity only: semantic truth is NOT checked.
//
// verifier-2.0.0: the event list is NOT assumed complete.
//   mode "full"  (default): audits the complete history at one snapshot block. Each subject's versions are enumerated from contract
//                storage (versionCount / versionAt / getVersion), a code path independent of the event logs; events are a cross-check.
//                Completeness checks: logs requested from <= the deployment block, every log chunk answered, observed registrations ==
//                totalVersions == sum of per-subject versionCount, per-subject events == storage history, heads, and (optional)
//                an explicit expected-subject inventory. `complete` is true only if all of them pass.
//   mode "range": verifies only the events in [fromBlock, toBlock]; never reports `complete`.
// verifier-2.1.0: identity commitment. A record that names its subject (course, lecture, slide, stream) must hash to the slideKey it
//   is registered under (the contract cannot check this: it never sees the record).
// verifier-2.2.0: optional verifier-held registrar policy (`trustedRegistrars`). Without it, registrar authorization rests only on the
//   contract's own allowlist, which the contract owner controls (on a private chain: the operator) and which a redeployment replaces;
//   events and storage are merely checked to agree on the registrar. With it, every audited version must have been registered by an
//   address the verifier pinned independently (the registry analogue of a pinned signing key), else `registrar_not_trusted`.
//   This is an authorization finding: it makes `ok` false but does not affect `complete`. Default (null) = 2.1.0 behaviour.
// Trust limit: completeness is relative to the state served by the RPC endpoint. A node that lies coherently about BOTH logs and
// storage is not detectable from one endpoint (query independent endpoints; not run). See docs/24 §2.
import { keccak256, toBytes, isAddress } from "viem";
import { recordHash, versionKeyOf, slideKey } from "./canonical.js";

const KINDS = ["Initial", "Revision", "Correction", "Retraction", "Migrated"];
const ZERO = "0x" + "00".repeat(32);
// Subject identity named by a record (slidechain-record-v1: course, lecture, slide, stream); null if the record does not name one.
export const recordSubject = (rec) => (rec && rec.course !== undefined && rec.stream !== undefined && Number.isInteger(rec.lecture) &&
  Number.isInteger(rec.slide) ? slideKey(rec.course, rec.lecture, rec.slide, rec.stream) : null);
// Findings that mean the audited history may be incomplete or inconsistent (as opposed to content/commitment problems).
export const COMPLETENESS_FINDINGS = new Set(["deploy_block_unknown", "range_starts_after_deployment", "empty_block_range", "deploy_tx_not_found",
  "log_range_failed", "log_outside_requested_range", "log_from_other_address", "log_removed_flag", "duplicate_log", "event_missing",
  "event_without_storage", "event_order_mismatch", "version_not_in_storage", "head_mismatch", "total_events_mismatch",
  "subjects_missing_from_events", "expected_subject_missing", "expected_version_count_mismatch", "unexpected_subject"]);

export async function verifyRegistry({ publicClient, address, abi, pinned = {}, store = new Map(), receipts = [], mode = "full",
  expectedSubjects = null, strictInventory = false, logChunk = null, trustedRegistrars = null }) {
  if (mode !== "full" && mode !== "range") throw new Error(`unknown mode ${mode}`);
  let trusted = null;  // verifier-held registrar policy (lower-case addresses); null = none
  if (trustedRegistrars !== null && trustedRegistrars !== undefined) {
    const list = [...trustedRegistrars];
    const bad = list.filter((a) => typeof a !== "string" || !isAddress(a, { strict: false }));
    if (bad.length) throw new Error(`trustedRegistrars: invalid address(es) ${bad.join(", ")}`);
    trusted = new Set(list.map((a) => a.toLowerCase()));
  }
  const registrarsObserved = new Set();
  const findings = [];
  const add = (type, detail = {}) => findings.push({ type, ...detail });
  const lc = (x) => x?.toLowerCase();

  // 0. Snapshot: every storage read and the log range end at the same block, so a registration landing mid-audit cannot
  //    look like an omission.
  const snapshotBlock = pinned.toBlock ?? await publicClient.getBlockNumber();
  const read = (functionName, args = []) => publicClient.readContract({ address, abi, functionName, args, blockNumber: snapshotBlock });

  // 1. Chain / contract identity. chainId + address alone do NOT authenticate a private chain (see docs/05 §5).
  const chainId = await publicClient.getChainId();
  if (pinned.chainId !== undefined && chainId !== pinned.chainId) add("chain_id_mismatch", { expected: pinned.chainId, got: chainId });
  const code = await publicClient.getCode({ address, blockNumber: snapshotBlock });
  if (!code || code === "0x") add("no_contract_code", { address });
  else if (pinned.codeHash && keccak256(code) !== pinned.codeHash) add("code_hash_mismatch", { got: keccak256(code) });
  let deployBlock = pinned.deployBlock !== undefined ? BigInt(pinned.deployBlock) : null;
  if (pinned.deployTxHash) {
    try {
      const rc = await publicClient.getTransactionReceipt({ hash: pinned.deployTxHash });
      if (lc(rc.contractAddress) !== lc(address)) add("deploy_tx_address_mismatch", {});
      if (pinned.deployBlockHash && rc.blockHash !== pinned.deployBlockHash) add("deploy_block_hash_mismatch", { got: rc.blockHash });
      if (deployBlock !== null && rc.blockNumber !== deployBlock) add("deploy_block_number_mismatch", { pinned: deployBlock, got: rc.blockNumber });
      deployBlock ??= rc.blockNumber;
    } catch { add("deploy_tx_not_found", { hash: pinned.deployTxHash }); }
  }

  // 2. Log range. Full history must start at or before the deployment block; every chunk must be answered.
  const fromBlock = pinned.fromBlock !== undefined ? BigInt(pinned.fromBlock) : 0n;
  if (mode === "full" && fromBlock > 0n) {
    if (deployBlock === null) add("deploy_block_unknown", { fromBlock });
    else if (fromBlock > deployBlock) add("range_starts_after_deployment", { fromBlock, deployBlock });
  }
  if (fromBlock > snapshotBlock) add("empty_block_range", { fromBlock, toBlock: snapshotBlock });
  const step = logChunk ? BigInt(logChunk) : snapshotBlock - fromBlock + 1n;
  const logs = []; const seen = new Set(); let chunks = 0, chunksFailed = 0;
  for (let lo = fromBlock; lo <= snapshotBlock; lo += step) {
    const hi = lo + step - 1n < snapshotBlock ? lo + step - 1n : snapshotBlock;
    chunks++;
    let got;
    try { got = await publicClient.getContractEvents({ address, abi, eventName: "VersionRegistered", fromBlock: lo, toBlock: hi }); }
    catch (e) { chunksFailed++; add("log_range_failed", { fromBlock: lo, toBlock: hi, error: String(e?.shortMessage ?? e).slice(0, 120) }); continue; }
    if (!Array.isArray(got)) { chunksFailed++; add("log_range_failed", { fromBlock: lo, toBlock: hi, error: "non-array response" }); continue; }
    for (const e of got) {
      const id = `${e.transactionHash}:${e.logIndex}`;
      if (e.blockNumber == null || e.blockNumber < lo || e.blockNumber > hi) { add("log_outside_requested_range", { id, blockNumber: e.blockNumber }); continue; }
      if (e.address && lc(e.address) !== lc(address)) { add("log_from_other_address", { id }); continue; }
      if (e.removed) { add("log_removed_flag", { id }); continue; }
      if (seen.has(id)) { add("duplicate_log", { id }); continue; }
      seen.add(id); logs.push(e);
    }
  }
  logs.sort((a, b) => (a.blockNumber === b.blockNumber ? a.logIndex - b.logIndex : a.blockNumber < b.blockNumber ? -1 : 1));
  const evBySubject = new Map();
  for (const e of logs) {
    if (!evBySubject.has(e.args.slideKey)) evBySubject.set(e.args.slideKey, []);
    evBySubject.get(e.args.slideKey).push(e);
  }

  // Content and commitment checks for one stored version (shared by both modes).
  let versionsChecked = 0;
  const checkRegistrar = (key, v) => {
    registrarsObserved.add(v.registrar.toLowerCase());
    if (trusted && !trusted.has(v.registrar.toLowerCase())) add("registrar_not_trusted", { versionKey: key, registrar: v.registrar });
  };
  const checkContent = (key, v, uri) => {
    const rec = store.get(key);
    if (rec === undefined) { add("content_missing", { versionKey: key, uri }); return; }
    if (recordHash(rec) !== v.recordHash) add("record_hash_mismatch", { versionKey: key });
    const c = rec.commitments ?? {};
    for (const f of ["inputsDigest", "modelDigest", "promptDigest", "codeDigest"]) {
      if (c[f] !== undefined && c[f] !== v[f]) add("metadata_contradiction", { versionKey: key, field: f });
      if (c[f] === undefined) add("record_lacks_commitment", { versionKey: key, field: f });
    }
    if (rec.kind !== undefined && rec.kind !== KINDS[v.kind]) add("metadata_contradiction", { versionKey: key, field: "kind" });
    const named = recordSubject(rec);
    if (named !== null && named !== v.slideKey) add("subject_identity_mismatch", { versionKey: key });
  };
  const crossCheckEvent = (e, key, v) => {
    if (e.args.versionKey !== key) { add("event_order_mismatch", { slideKey: v.slideKey, expected: key, got: e.args.versionKey }); return false; }
    if (e.args.recordHash !== v.recordHash || e.args.parentKey !== v.parentKey || Number(e.args.versionNumber) !== Number(v.versionNumber) ||
        lc(e.args.registrar) !== lc(v.registrar)) add("event_storage_mismatch", { versionKey: key });
    if (keccak256(toBytes(e.args.uri)) !== v.locationCommitment) add("uri_commitment_mismatch", { versionKey: key });
    return true;
  };
  const getVersion = async (key) => {
    try { return await read("getVersion", [key]); } catch { add("version_not_in_storage", { versionKey: key }); return null; }
  };

  let totalVersions = null, storageVersions = 0;
  const inventory = expectedSubjects === null ? null
    : expectedSubjects instanceof Map ? expectedSubjects : new Map([...expectedSubjects].map((s) => [s, null]));

  if (mode === "full") {
    // 3a. Independent path: enumerate each subject's history from storage (subjects from the logs UNION the inventory).
    const subjects = new Set([...evBySubject.keys(), ...(inventory ? inventory.keys() : [])]);
    for (const sKey of subjects) {
      const n = Number(await read("versionCount", [sKey]));
      storageVersions += n;
      const evs = evBySubject.get(sKey) ?? [];
      if (inventory) {
        if (!inventory.has(sKey)) { if (strictInventory) add("unexpected_subject", { slideKey: sKey }); }
        else if (n === 0) add("expected_subject_missing", { slideKey: sKey });
        else if (inventory.get(sKey) != null && inventory.get(sKey) !== n) add("expected_version_count_mismatch", { slideKey: sKey, expected: inventory.get(sKey), got: n });
      }
      let parent = ZERO, last = ZERO;
      for (let i = 0; i < n; i++) {
        const key = await read("versionAt", [sKey, BigInt(i)]);
        const v = await getVersion(key);
        if (!v) continue;
        if (v.slideKey !== sKey) add("subject_mismatch", { versionKey: key });
        if (versionKeyOf({ ...v, kind: v.kind }) !== key) add("version_key_mismatch", { versionKey: key });
        if (v.parentKey !== parent) add("parent_link_broken", { versionKey: key });
        if (Number(v.versionNumber) !== i + 1) add("version_number_gap", { versionKey: key, number: v.versionNumber });
        checkRegistrar(key, v);
        const e = evs[i];
        if (!e) add("event_missing", { slideKey: sKey, versionNumber: i + 1, versionKey: key });
        else crossCheckEvent(e, key, v);
        checkContent(key, v, e?.args.uri);
        parent = key; last = key; versionsChecked++;
      }
      if (evs.length > n) add("event_without_storage", { slideKey: sKey, events: evs.length, stored: n });
      if ((await read("head", [sKey])) !== last) add("head_mismatch", { slideKey: sKey });
    }
    // 3b. Global counts: three independently obtained totals must agree.
    totalVersions = Number(await read("totalVersions"));
    if (logs.length !== totalVersions) add("total_events_mismatch", { events: logs.length, totalVersions });
    if (storageVersions !== totalVersions) add("subjects_missing_from_events", { enumerated: storageVersions, totalVersions });
  } else {
    // 3c. Range mode: each observed event is checked against storage; nothing is said about events outside the range.
    for (const e of logs) {
      const key = e.args.versionKey;
      const v = await getVersion(key);
      if (!v) continue;
      if (versionKeyOf({ ...v, kind: v.kind }) !== key) add("version_key_mismatch", { versionKey: key });
      if (v.slideKey !== e.args.slideKey) add("subject_mismatch", { versionKey: key });
      checkRegistrar(key, v);
      crossCheckEvent(e, key, v);
      checkContent(key, v, e.args.uri);
      versionsChecked++;
    }
  }

  // 4. Receipts held by the verifier must still exist (detects reset/replacement of a private chain).
  for (const r of receipts) {
    const ok = await read("verify", [r.versionKey, r.recordHash]);
    if (!ok) add("receipt_missing", { versionKey: r.versionKey });
  }
  const ok = findings.length === 0;
  // complete: the FULL history at snapshotBlock was observed and is internally consistent (content findings do not affect it).
  const complete = mode === "full" && !findings.some((f) => COMPLETENESS_FINDINGS.has(f.type) || f.type.startsWith("chain_id") ||
    f.type.startsWith("code_hash") || f.type.startsWith("deploy_") || f.type === "no_contract_code");
  return { ok, verifier: VERIFIER_VERSION, mode, complete, chainId,
    coverage: { fromBlock, toBlock: snapshotBlock, deployBlock, logChunks: chunks, logChunksFailed: chunksFailed },
    subjects: mode === "full" ? new Set([...evBySubject.keys(), ...(inventory ? inventory.keys() : [])]).size : evBySubject.size,
    eventsObserved: logs.length, totalVersions, storageVersions: mode === "full" ? storageVersions : null,
    expectedSubjects: inventory ? inventory.size : null, versionsChecked, receiptsChecked: receipts.length,
    trust: {
      chainIdentity: ["chainId", "codeHash", "deployTxHash", "deployBlockHash"].filter((k) => pinned[k] !== undefined),
      registrarPolicy: trusted ? "verifier_held" : "contract_allowlist_only",
      trustedRegistrars: trusted ? trusted.size : null,
      registrarsObserved: [...registrarsObserved].sort(),
      rpc: "single endpoint; a coherently lying node is not detectable",
    },
    findings };
}

export const VERIFIER_VERSION = "verifier-2.2.0";
