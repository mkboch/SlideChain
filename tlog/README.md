# tlog — transparency-log baseline (B5) for SlideChain

LOCAL ONLY. `cmd/sctlog` appends SlideChain provenance leaves to a Tessera log and verifies one independently. Each leaf has the same
Registration fields and `versionKey` as the versioned registry. The log is Tessera v1.0.4: POSIX driver, C2SP tlog-tiles, RFC 6962,
signed-note checkpoints.

- **Witness:** litewitness from filippo.io/torchwood v0.10.0 (C2SP tlog-witness), run by `chain/bench/tlog_matrix.js` and `tlog_perf.js`.
  It is a separate process with its own key, but **it is not independent**: same person, same host.
- **Toolchain:** Go ≥ 1.27 (the module requires go 1.27.0; an older Go auto-downloads it unless `GOTOOLCHAIN=local`). Dependencies are locked
  by `go.sum`. The witness binaries are not part of the module and are installed at a pinned version.

```bash
go test ./...
go build -o bin/sctlog ./cmd/sctlog
GOBIN=$PWD/bin go install filippo.io/torchwood/cmd/litewitness@v0.10.0 filippo.io/torchwood/cmd/witnessctl@v0.10.0
cd ../chain && npm ci && node bench/tlog_matrix.js   # B5 attack matrix on synthetic records (needs ssh-agent)
```

`chain/bench/tlog_perf.js` (matched performance) additionally needs the canonical history records, which are not distributed.
