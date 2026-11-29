// Canonical record serialization shared by the contract tests, baselines and benchmarks.
// canonical-json-v1: UTF-8, object keys sorted by code unit, no insignificant whitespace, arrays keep order.
// Numbers: integers only (non-integers must be encoded as strings by the record builder; enforced here), so Python and
// JavaScript serializations are byte-identical (tested in tests/test_provenance_record.py).
import { createHash } from "node:crypto";
import { encodeAbiParameters, keccak256 } from "viem";

export const CANONICAL_VERSION = "canonical-json-v1";

export function canonicalize(value) {
  if (value === null || typeof value !== "object") {
    if (typeof value === "number" && !Number.isSafeInteger(value)) throw new Error("canonical-json-v1 allows only safe integers");
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) return "[" + value.map(canonicalize).join(",") + "]";
  const keys = Object.keys(value).filter((k) => value[k] !== undefined).sort();
  return "{" + keys.map((k) => JSON.stringify(k) + ":" + canonicalize(value[k])).join(",") + "}";
}

export function sha256Hex(data) {
  return "0x" + createHash("sha256").update(data).digest("hex");
}

export function recordHash(record) {
  return sha256Hex(Buffer.from(canonicalize(record), "utf8"));
}

// Subject key: one append-only version stream per (course, lecture, slide, stream). streamId = model id for semantic records.
export function slideKey(courseId, lectureId, slideId, streamId = "") {
  return keccak256(encodeAbiParameters([{ type: "string" }, { type: "uint32" }, { type: "uint32" }, { type: "string" }],
    [courseId, lectureId, slideId, streamId]));
}

// Mirrors VersionedProvenanceRegistry.versionKeyOf (v1.1): binds every commitment of a Registration.
export function versionKeyOf(r) {
  const b = { type: "bytes32" };
  return keccak256(encodeAbiParameters([b, b, b, b, b, b, b, { type: "uint8" }],
    [r.slideKey, r.recordHash, r.parentKey, r.inputsDigest, r.modelDigest, r.promptDigest, r.codeDigest, r.kind]));
}

// Synthetic, clearly non-real provenance record generator for tests/benchmarks (no lecture content).
export function syntheticRecord(lecture, slide, version, extra = {}) {
  return {
    schema: "slidechain-record-synthetic-v1",
    lecture, slide, version,
    model: { id: "synthetic/model", revision: "0".repeat(40) },
    concepts: [{ term: `term-${lecture}-${slide}-${version}`, category: "physics" }],
    triples: [],
    ...extra,
  };
}

export const ZERO32 = "0x" + "00".repeat(32);
