// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title VersionedProvenanceRegistry (SlideChain revision, design v1.1 — NOT the legacy contract)
/// @dev v1.1: versionKey binds every commitment (record, parent, inputs, model, prompt, code, kind); kind rules enforced.
///      `slideKey` is a SUBJECT key: keccak256(abi.encode(courseId, lecture, slide, streamId)), streamId = model id.
/// @notice Append-only, linearly versioned commitments to off-chain semantic provenance records.
/// @dev What this contract can show: that a registrar key controlled by an allowlisted address committed a given
///      record digest, in a given order relative to other versions of the same slide, on THIS chain instance.
///      What it cannot show: that the committed content is correct, that the initial registration was truthful,
///      that off-chain content is still available, or that block.timestamp is accurate wall-clock time.
contract VersionedProvenanceRegistry {
    enum Kind { Initial, Revision, Correction, Retraction, Migrated }

    struct Version {
        bytes32 slideKey;           // keccak256(abi.encode(courseId, lectureId, slideId)); computed off-chain
        bytes32 recordHash;         // SHA-256 of the canonical provenance record (bytes, see docs/06 §3)
        bytes32 parentKey;          // versionKey of the previous head; 0x0 for the first version
        bytes32 inputsDigest;       // SHA-256 commitment to input assets (slide image, transcript)
        bytes32 modelDigest;        // SHA-256 commitment to model id + revision + weight manifest
        bytes32 promptDigest;       // SHA-256 commitment to prompt/decoding/config spec
        bytes32 codeDigest;         // SHA-256 commitment to harness/parser/normalizer code (e.g. git tree hash)
        bytes32 locationCommitment; // keccak256 of the URI string emitted in the event (URI is a hint, not content addressing)
        address registrar;
        uint64 blockTimestamp;      // block-producer controlled; not trusted wall-clock time
        uint32 versionNumber;       // 1-based position in the slide's chain
        Kind kind;
    }

    address public owner;
    mapping(address => bool) public isRegistrar;
    mapping(bytes32 => Version) private versions;         // versionKey => Version
    mapping(bytes32 => bytes32[]) private history;        // slideKey => versionKeys in order
    uint256 public totalVersions;

    event OwnerTransferred(address indexed previousOwner, address indexed newOwner);
    event RegistrarSet(address indexed registrar, bool allowed);
    event VersionRegistered(
        bytes32 indexed slideKey,
        bytes32 indexed versionKey,
        bytes32 indexed parentKey,
        bytes32 recordHash,
        uint32 versionNumber,
        Kind kind,
        address registrar,
        string uri
    );

    error NotOwner();
    error NotRegistrar(address caller);
    error ZeroValue(string field);
    error StaleParent(bytes32 expectedHead, bytes32 providedParent);
    error DuplicateVersion(bytes32 versionKey);
    error UnknownVersion(bytes32 versionKey);
    error LengthMismatch();
    error InvalidKind(Kind kind, bool firstVersion);

    struct Registration {
        bytes32 slideKey;
        bytes32 parentKey;
        bytes32 recordHash;
        bytes32 inputsDigest;
        bytes32 modelDigest;
        bytes32 promptDigest;
        bytes32 codeDigest;
        Kind kind;
        string uri;
    }

    constructor(address[] memory initialRegistrars) {
        owner = msg.sender;
        emit OwnerTransferred(address(0), msg.sender);
        for (uint256 i = 0; i < initialRegistrars.length; i++) {
            isRegistrar[initialRegistrars[i]] = true;
            emit RegistrarSet(initialRegistrars[i], true);
        }
    }

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroValue("newOwner");
        emit OwnerTransferred(owner, newOwner);
        owner = newOwner;
    }

    /// @notice Allow or revoke a registrar. Revocation does not erase versions it already registered.
    function setRegistrar(address registrar, bool allowed) external onlyOwner {
        isRegistrar[registrar] = allowed;
        emit RegistrarSet(registrar, allowed);
    }

    /// @notice Deterministic version identifier binding every commitment. Identical registration => identical key (idempotence guard);
    ///         any change to record, parent, inputs, model, prompt, code or kind => different key.
    function versionKeyOf(Registration calldata r) public pure returns (bytes32) {
        return keccak256(abi.encode(r.slideKey, r.recordHash, r.parentKey, r.inputsDigest, r.modelDigest, r.promptDigest,
            r.codeDigest, r.kind));
    }

    function register(Registration calldata r) external returns (bytes32) {
        if (!isRegistrar[msg.sender]) revert NotRegistrar(msg.sender);
        return _register(r);
    }

    /// @notice Batch registration (same checks per item; whole batch reverts on any failure).
    function registerBatch(Registration[] calldata rs) external returns (bytes32[] memory keys) {
        if (!isRegistrar[msg.sender]) revert NotRegistrar(msg.sender);
        keys = new bytes32[](rs.length);
        for (uint256 i = 0; i < rs.length; i++) {
            keys[i] = _register(rs[i]);
        }
    }

    function _register(Registration calldata r) private returns (bytes32 key) {
        if (r.slideKey == bytes32(0)) revert ZeroValue("slideKey");
        if (r.recordHash == bytes32(0)) revert ZeroValue("recordHash");
        if (r.inputsDigest == bytes32(0)) revert ZeroValue("inputsDigest");
        if (r.modelDigest == bytes32(0)) revert ZeroValue("modelDigest");
        if (r.promptDigest == bytes32(0)) revert ZeroValue("promptDigest");
        if (r.codeDigest == bytes32(0)) revert ZeroValue("codeDigest");
        bytes32[] storage h = history[r.slideKey];
        bytes32 currentHead = h.length == 0 ? bytes32(0) : h[h.length - 1];
        // Linear history: the parent must be the current head (compare-and-swap); prevents forks and silent overwrite.
        if (r.parentKey != currentHead) revert StaleParent(currentHead, r.parentKey);
        bool first = h.length == 0;
        bool firstKind = r.kind == Kind.Initial || r.kind == Kind.Migrated;
        if (first != firstKind) revert InvalidKind(r.kind, first);
        key = versionKeyOf(r);
        if (versions[key].registrar != address(0)) revert DuplicateVersion(key);
        uint32 n = uint32(h.length + 1);
        versions[key] = Version({
            slideKey: r.slideKey,
            recordHash: r.recordHash,
            parentKey: r.parentKey,
            inputsDigest: r.inputsDigest,
            modelDigest: r.modelDigest,
            promptDigest: r.promptDigest,
            codeDigest: r.codeDigest,
            locationCommitment: keccak256(bytes(r.uri)),
            registrar: msg.sender,
            blockTimestamp: uint64(block.timestamp),
            versionNumber: n,
            kind: r.kind
        });
        h.push(key);
        totalVersions += 1;
        emit VersionRegistered(r.slideKey, key, r.parentKey, r.recordHash, n, r.kind, msg.sender, r.uri);
    }

    // ------------------------------------------------------------------ audit / export

    function head(bytes32 slideKey) external view returns (bytes32) {
        bytes32[] storage h = history[slideKey];
        return h.length == 0 ? bytes32(0) : h[h.length - 1];
    }

    function versionCount(bytes32 slideKey) external view returns (uint256) {
        return history[slideKey].length;
    }

    function versionAt(bytes32 slideKey, uint256 index) external view returns (bytes32) {
        return history[slideKey][index];
    }

    function getVersion(bytes32 versionKey) external view returns (Version memory) {
        Version memory v = versions[versionKey];
        if (v.registrar == address(0)) revert UnknownVersion(versionKey);
        return v;
    }

    /// @notice True iff `versionKey` exists and commits to exactly `recordHash` (byte integrity only, not truth).
    function verify(bytes32 versionKey, bytes32 recordHash) external view returns (bool) {
        Version storage v = versions[versionKey];
        return v.registrar != address(0) && v.recordHash == recordHash;
    }
}
