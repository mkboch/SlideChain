// Gas-ledger replay (evidence package, NOT part of the repository's experiments).
// Replays the SAME 9,102 registrations (same manifest, order and batch size 50 as chain/bench/registry_trial.js) on a FRESH,
// in-process, private Hardhat EDR chain that exists only inside this process (nothing persistent is reset or rewritten), and
// records what the preserved reports aggregate away: the gas of every transaction receipt, and the on-chain version stream of
// every subject (versionKey, parentKey, recordHash, kind, registrar, block). Python (s06_provenance.py) then recomputes every
// version key independently (own ABI encoding + keccak) and compares.
// Run from chain/:  GAS_LEDGER_OUT=<dir> npx hardhat run <this file>
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
const CHAIN = process.cwd();   // must be chain/ (the Hardhat project); hardhat is resolved from there, not from this file
const { network } = await import(pathToFileURL(createRequire(join(CHAIN, "package.json")).resolve("hardhat")).href);
const ROOT = join(CHAIN, "..");
const { recordHash, slideKey, versionKeyOf, ZERO32 } = await import(pathToFileURL(join(CHAIN, "lib", "canonical.js")).href);
const OUT = process.env.GAS_LEDGER_OUT;
if (!OUT) throw new Error("GAS_LEDGER_OUT not set");
mkdirSync(OUT, { recursive: true });
const BATCH = 50;
const KIND = { Initial: 0, Revision: 1, Correction: 2 };
const KNAME = ["Initial", "Revision", "Correction", "Retraction", "Migrated"];

const manifest = readFileSync(join(ROOT, "results/provenance_v2/histories/manifest.tsv"), "utf8");
const lines = manifest.trimEnd().split(/\r?\n/);
const hdr = lines[0].split("\t");
const rows = lines.slice(1).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [hdr[i], v])));
const COURSE = JSON.parse(readFileSync(join(ROOT, rows[0].store_path), "utf8")).course;
const regs = [], lastKey = new Map(), bySubject = new Map();
for (const r of rows) {
  const rec = JSON.parse(readFileSync(join(ROOT, r.store_path), "utf8"));
  if (recordHash(rec) !== r.record_hash) throw new Error("record hash mismatch " + r.store_path);
  const S = slideKey(COURSE, Number(r.lecture), Number(r.slide), r.model);
  const g = { slideKey: S, parentKey: lastKey.get(S) ?? ZERO32, recordHash: r.record_hash, inputsDigest: r.inputsDigest, modelDigest: r.modelDigest,
    promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: KIND[r.kind], uri: `store://${r.store_path}` };
  const k = versionKeyOf(g);
  regs.push({ g, k, version: Number(r.version), kindName: r.kind, row: r });
  lastKey.set(S, k);
  (bySubject.get(S) ?? bySubject.set(S, []).get(S)).push(k);
}
const conn = await network.connect();
const [, registrar] = await conn.viem.getWalletClients();
const pc = await conn.viem.getPublicClient();
const c = await conn.viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
const deployRc = await pc.getTransactionReceipt({ hash: ev0.transactionHash });
const txs = [{ tx_index: 0, operation: "deploy", version_level: "", n_versions: 0, kinds: "", gas_used: Number(deployRc.gasUsed), block: Number(deployRc.blockNumber), status: deployRc.status }];
let ti = 1;
for (const v of [1, 2, 3]) {
  const lvl = regs.filter((x) => x.version === v);
  for (let i = 0; i < lvl.length; i += BATCH) {
    const b = lvl.slice(i, i + BATCH);
    const rc = await pc.waitForTransactionReceipt({ hash: await c.write.registerBatch([b.map((x) => x.g)], { account: registrar.account }) });
    const kinds = {};
    for (const x of b) kinds[x.kindName] = (kinds[x.kindName] ?? 0) + 1;
    txs.push({ tx_index: ti++, operation: "registerBatch", version_level: v, n_versions: b.length, kinds: JSON.stringify(kinds),
      gas_used: Number(rc.gasUsed), block: Number(rc.blockNumber), status: rc.status });
  }
}
// on-chain version streams (read back from contract storage)
const out = [];
let si = 0;
for (const [S, keys] of bySubject) {
  si++;
  const n = Number(await c.read.versionCount([S]));
  const head = await c.read.head([S]);
  for (let i = 0; i < n; i++) {
    const k = await c.read.versionAt([S, BigInt(i)]);
    const v = await c.read.getVersion([k]);
    out.push({ subject_index: si, slideKey: S, version_index: i + 1, versionKey_onchain: k, versionKey_offchain: keys[i] ?? "",
      parentKey_onchain: v.parentKey, recordHash_onchain: v.recordHash, kind_onchain: KNAME[v.kind],
      registrar_is_trusted: v.registrar.toLowerCase() === registrar.account.address.toLowerCase(), is_head: k === head, n_versions_onchain: n });
  }
}
const csv = (rs) => [Object.keys(rs[0]).join(","), ...rs.map((r) => Object.values(r).map((x) => (typeof x === "string" && x.includes(",")) ? `"${x.replace(/"/g, '""')}"` : x).join(","))].join("\n") + "\n";
writeFileSync(join(OUT, "gas_transactions.csv"), csv(txs));
writeFileSync(join(OUT, "onchain_versions.csv"), csv(out));
writeFileSync(join(OUT, "meta.json"), JSON.stringify({ chain: "fresh in-process Hardhat EDR (chainId " + (await pc.getChainId()) + "), automine", contract: "VersionedProvenanceRegistry",
  node: process.version, n_tx: txs.length, n_versions: out.length, total_versions_contract: Number(await c.read.totalVersions()), generated_utc: new Date().toISOString() }, null, 1));
console.log(JSON.stringify({ n_tx: txs.length, gas_total_batches: txs.slice(1).reduce((a, t) => a + t.gas_used, 0), deploy_gas: txs[0].gas_used, versions: out.length }));
