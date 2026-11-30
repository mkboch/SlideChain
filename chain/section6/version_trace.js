// Section VI: provenance-based tracing of semantic changes on a FRESH, ISOLATED, in-process local registry.
// Registers the versions of a history manifest (same Registration fields, order and contract as the 9,102-version history), then
// for every subject and every later version k >= 2 audits the pair (version 1, version k) as an auditor would:
//   T1 which semantic statements changed      -> diff of the two off-chain records, each first verified against on-chain recordHash
//   T2 which committed context fields changed -> on-chain inputs/model/prompt/code digests of the two versions
//   T3 authorized parent-child relationship   -> walk parentKey from version k to the root; registrar trusted; numbering
//   T4 head at a recorded checkpoint          -> head(subject) read at the block recorded after each registration level
//   T5 silent replacement is inconsistent     -> (a) version-k bytes served as version 1, (b) verify(v1, hash(vk)), (c) v1 claimed as head
//   T6 off-chain evidence available           -> both records present and hash-consistent
// plus whole-registry verifier runs: honest, one record withheld, one record substituted (negative controls).
// Nothing here touches the original 9,102-version history: this chain exists only inside this process.
//
// The records are restricted (they embed model outputs), so this needs the research data. From chain/:
//   R-low history subset (276 subjects, 822 versions; subjects listed by scripts/section6/s6_alternative_generations.py):
//     TRACE_MANIFEST=$SLIDECHAIN_ROOT/results/provenance_v2/histories/manifest.tsv TRACE_BASE=$SLIDECHAIN_ROOT \
//     TRACE_SUBJECTS=$SLIDECHAIN_WORK/section6/alt_subjects.txt TRACE_OUT=$SLIDECHAIN_WORK/section6/traces \
//     TRACE_LABEL=alternative_generation npx hardhat run section6/version_trace.js
//   modality records (483 subjects x 4 versions; built by scripts/section6/s6_build_modality_records.py), for v in current extended:
//     TRACE_MANIFEST=$SLIDECHAIN_WORK/section6/modality_manifest_$v.tsv TRACE_BASE=$SLIDECHAIN_WORK/section6 \
//     TRACE_OUT=$SLIDECHAIN_WORK/section6/traces TRACE_LABEL=modality_$v npx hardhat run section6/version_trace.js
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join, isAbsolute } from "node:path";
import { network } from "hardhat";
import { recordHash, slideKey, versionKeyOf, sha256Hex, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";
const { MANIFEST, BASE, OUT, LABEL } = { MANIFEST: process.env.TRACE_MANIFEST, BASE: process.env.TRACE_BASE, OUT: process.env.TRACE_OUT, LABEL: process.env.TRACE_LABEL };
for (const [k, v] of Object.entries({ TRACE_MANIFEST: MANIFEST, TRACE_BASE: BASE, TRACE_OUT: OUT, TRACE_LABEL: LABEL })) if (!v) throw new Error(`${k} is required`);
const SUBJECTS = process.env.TRACE_SUBJECTS ? new Set(readFileSync(process.env.TRACE_SUBJECTS, "utf8").trim().split(/\r?\n/)) : null;
mkdirSync(OUT, { recursive: true });
const KIND = { Initial: 0, Revision: 1, Correction: 2 };
const KN = ["Initial", "Revision", "Correction", "Retraction", "Migrated"];
const lines = readFileSync(MANIFEST, "utf8").trimEnd().split(/\r?\n/);
const hdr = lines[0].split("\t");
let rows = lines.slice(1).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [hdr[i], v])));
const sid = (r) => `${r.lecture}|${r.slide}|${r.model}`;
if (SUBJECTS) rows = rows.filter((r) => SUBJECTS.has(sid(r)));
const path = (p) => (isAbsolute(p) ? p : join(BASE, p));
const COURSE = JSON.parse(readFileSync(path(rows[0].store_path), "utf8")).course;
const subj = new Map();
for (const r of rows) (subj.get(sid(r)) ?? subj.set(sid(r), []).get(sid(r))).push(r);
for (const v of subj.values()) v.sort((a, b) => +a.version - +b.version);
// keys
const regs = [], store = new Map(), bytesOf = new Map(), keyOf = new Map(), inventory = new Map();
for (const [s, vs] of subj) {
  const [L, S, M] = s.split("|");
  const SK = slideKey(COURSE, +L, +S, M);
  let parent = ZERO32;
  for (const r of vs) {
    const bytes = readFileSync(path(r.store_path), "utf8");
    const rec = JSON.parse(bytes);
    if (recordHash(rec) !== r.record_hash || sha256Hex(Buffer.from(bytes)) !== r.record_hash) throw new Error("record hash mismatch " + r.store_path);
    const g = { slideKey: SK, parentKey: parent, recordHash: r.record_hash, inputsDigest: r.inputsDigest, modelDigest: r.modelDigest,
      promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: KIND[r.kind], uri: `store://${r.store_path}` };
    const k = versionKeyOf(g);
    regs.push({ g, k, version: +r.version, s });
    store.set(k, rec); bytesOf.set(k, bytes); keyOf.set(`${s}|${r.version}`, k); parent = k;
  }
  inventory.set(SK, vs.length);
}
const conn = await network.connect();
const [, registrar] = await conn.viem.getWalletClients();
const pc = await conn.viem.getPublicClient();
const c = await conn.viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
const checkpoint = {};
const maxV = Math.max(...regs.map((x) => x.version));
for (let v = 1; v <= maxV; v++) {
  const lvl = regs.filter((x) => x.version === v);
  for (let i = 0; i < lvl.length; i += 50) {
    await pc.waitForTransactionReceipt({ hash: await c.write.registerBatch([lvl.slice(i, i + 50).map((x) => x.g)], { account: registrar.account }) });
  }
  checkpoint[v] = await pc.getBlockNumber();       // recorded checkpoint after registration level v
}
const read = (fn, args, blockNumber) => pc.readContract({ address: c.address, abi: c.abi, functionName: fn, args, ...(blockNumber !== undefined ? { blockNumber } : {}) });
// raw (unnormalised) statement sets of a record; normalisation is applied in the Python cross-check
const norm = (x) => String(x ?? "").normalize("NFKC").toLowerCase().replace(/\s+/g, " ").trim();
const statements = (rec) => ({
  concepts: new Set((rec.tasks.concepts.items ?? []).map((i) => norm(i.term))),
  triples: new Set((rec.tasks.triples.items ?? []).map((i) => [norm(i.s), norm(i.p), norm(i.o)].join(" | "))),
  status: `${rec.tasks.concepts.parse_status}/${rec.tasks.triples.parse_status}`,
});
const diff = (a, b) => ({ added: [...b].filter((x) => !a.has(x)).length, removed: [...a].filter((x) => !b.has(x)).length, unchanged: [...a].filter((x) => b.has(x)).length });
const out = [];
const trusted = registrar.account.address.toLowerCase();
for (const [s, vs] of subj) {
  const SK = slideKey(COURSE, ...s.split("|").map((x, i) => (i < 2 ? +x : x)));
  const k1 = keyOf.get(`${s}|1`);
  const v1 = await read("getVersion", [k1]);
  const headNow = await read("head", [SK]);
  for (const r of vs.slice(1)) {
    const kk = keyOf.get(`${s}|${r.version}`);
    const vk = await read("getVersion", [kk]);
    // T6 + verified records
    const b1 = bytesOf.get(k1), bk = bytesOf.get(kk);
    const avail = b1 !== undefined && bk !== undefined && sha256Hex(Buffer.from(b1)) === v1.recordHash && sha256Hex(Buffer.from(bk)) === vk.recordHash;
    // T1
    const A = statements(JSON.parse(b1)), B = statements(JSON.parse(bk));
    const dc = diff(A.concepts, B.concepts), dt = diff(A.triples, B.triples);
    // T2
    const fields = ["inputsDigest", "modelDigest", "promptDigest", "codeDigest"].filter((f) => v1[f] !== vk[f]);
    const recK = JSON.parse(bk);
    // T3
    let cur = kk, steps = 0, chainOk = true;
    while (cur !== ZERO32) {
      const v = await read("getVersion", [cur]);
      chainOk &&= v.registrar.toLowerCase() === trusted && (await read("versionAt", [SK, BigInt(v.versionNumber - 1)])) === cur;
      cur = v.parentKey; steps++;
      if (steps > 10) { chainOk = false; break; }
    }
    chainOk &&= steps === Number(vk.versionNumber) && vk.versionNumber === +r.version;
    const directParentOk = vk.parentKey === keyOf.get(`${s}|${+r.version - 1}`);
    // T4
    const headAt1 = await read("head", [SK], checkpoint[1]);
    const headAtK = await read("head", [SK], checkpoint[+r.version]);
    const headOk = headAt1 === k1 && headAtK === kk;
    // T5
    const servedAsV1 = sha256Hex(Buffer.from(bk)) !== v1.recordHash;                 // later bytes presented as version 1 -> mismatch
    const verifyFalse = (await read("verify", [k1, vk.recordHash])) === false;          // contract confirms they are not version 1
    const staleHeadDetected = headNow !== k1;                                             // "v1 is current" contradicts head()
    out.push({ trace_set: LABEL, lecture: +s.split("|")[0], slide: +s.split("|")[1], model: s.split("|")[2], compared_versions: `1->${r.version}`,
      kind_later: KN[vk.kind], condition_later: recK.derivation?.condition ?? "", condition_initial: store.get(k1).derivation?.condition ?? "primary",
      T1_concepts_added: dc.added, T1_concepts_removed: dc.removed, T1_concepts_unchanged: dc.unchanged,
      T1_triples_added: dt.added, T1_triples_removed: dt.removed, T1_triples_unchanged: dt.unchanged,
      T1_status_initial: A.status, T1_status_later: B.status,
      T1_semantic_change_recovered: dc.added + dc.removed + dt.added + dt.removed > 0 || A.status !== B.status,
      T2_onchain_fields_changed: fields.join(";") || "none", T2_record_declares_derivation: recK.derivation ? JSON.stringify({ type: recK.derivation.type, condition: recK.derivation.condition }) : "",
      T3_parent_chain_ok: chainOk, T3_direct_parent_ok: directParentOk, T3_registrar_trusted: vk.registrar.toLowerCase() === trusted,
      T4_head_at_checkpoint_ok: headOk, T4_checkpoint_blocks: `${checkpoint[1]}/${checkpoint[+r.version]}`,
      T5_served_as_v1_detected: servedAsV1, T5_verify_rejects: verifyFalse, T5_stale_head_claim_detected: staleHeadDetected || +r.version === 1,
      T6_offchain_available_and_consistent: avail,
      trace_success: avail && chainOk && directParentOk && headOk && servedAsV1 && verifyFalse && (staleHeadDetected || +r.version === 1) });
  }
}
// whole-registry verifier runs
const pinned = { chainId: await pc.getChainId(), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash };
const base = { publicClient: pc, address: c.address, abi: c.abi, pinned, expectedSubjects: inventory, strictInventory: true, trustedRegistrars: [registrar.account.address] };
const honest = await verifyRegistry({ ...base, store });
const probe = regs.find((x) => x.version === 1).k;
const withheld = new Map(store); withheld.delete(probe);
const missing = await verifyRegistry({ ...base, store: withheld });
const later = regs.find((x) => x.version === 2);
const substituted = new Map(store); substituted.set(probe, store.get(later.k));
const subst = await verifyRegistry({ ...base, store: substituted });
const types = (r) => [...new Set(r.findings.map((f) => f.type))].join(";");
const csv = (rs) => [Object.keys(rs[0]).join(","), ...rs.map((r) => Object.values(r).map((x) => (typeof x === "string" && /[",]/.test(x)) ? `"${x.replace(/"/g, '""')}"` : x).join(","))].join("\n") + "\n";
writeFileSync(join(OUT, `${LABEL}_traces.csv`), csv(out));
const summary = { label: LABEL, verifier: VERIFIER_VERSION, chain: "fresh in-process Hardhat EDR (isolated test registry)", generated_utc: new Date().toISOString(),
  subjects: subj.size, versions: regs.length, checkpoints: Object.fromEntries(Object.entries(checkpoint).map(([k, v]) => [k, Number(v)])),
  traces: out.length, trace_success: out.filter((r) => r.trace_success).length,
  per_check: Object.fromEntries(["T1_semantic_change_recovered", "T3_parent_chain_ok", "T3_direct_parent_ok", "T4_head_at_checkpoint_ok", "T5_served_as_v1_detected", "T5_verify_rejects", "T5_stale_head_claim_detected", "T6_offchain_available_and_consistent"].map((k) => [k, out.filter((r) => r[k]).length])),
  onchain_fields_changed: out.reduce((m, r) => (m[r.T2_onchain_fields_changed] = (m[r.T2_onchain_fields_changed] ?? 0) + 1, m), {}),
  verifier_honest: { ok: honest.ok, complete: honest.complete, versionsChecked: honest.versionsChecked, findings: honest.findings.length },
  verifier_record_withheld: { ok: missing.ok, complete: missing.complete, finding_types: types(missing) },
  verifier_record_substituted: { ok: subst.ok, complete: subst.complete, finding_types: types(subst) },
  totalVersions: Number(await read("totalVersions", [])) };
writeFileSync(join(OUT, `${LABEL}_summary.json`), JSON.stringify(summary, null, 1));
console.log(JSON.stringify(summary, null, 1));
