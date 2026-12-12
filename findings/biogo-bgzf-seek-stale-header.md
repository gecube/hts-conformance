# biogo: after `Seek`, a concurrent `bgzf.Reader` can keep the previous block's `Header`

- Library: github.com/biogo/hts v1.4.5, package `bgzf` (`Reader.Seek`, reader created with `NewReader(r, rd)`,
  `rd > 1`).
- Verdict: **bug** (the exported, embedded `gzip.Header` of `Reader` no longer describes the block being read).
  Data read after the seek is correct; only `Header` (including `Header.Extra`, which holds the BGZF BSIZE) is
  stale. No SAM spec section involved.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+Seek+Header`, `+concurrent+seek`).

## Minimal input

`data/biogo-index-tile-boundary.bam`: three BGZF members, the header block at offset 0 (BSIZE 92), the record block
at 92 (BSIZE 76) and the EOF marker. Probe: `data/biogo-bgzf-seek-stale-header.go.txt` (open with
`bgzf.NewReader(f, 4)`, read 4 bytes, sleep 2 ms so read-ahead fills, `Seek(Offset{File: 92})`, decode BSIZE from
`Header.Extra`).

```
rd=4: Header.Extra after Seek = BC 02 00 5b 00 (BSIZE 92, block 0) in 200 of 200 runs; block 92 has BSIZE 76
rd=1: Header.Extra after Seek = BC 02 00 4b 00 (BSIZE 76) in 200 of 200 runs
```

## Why

In `Seek`, when the requested block is the one a read-ahead decompressor already holds
(`case dec = <-bg.working:` ... `if blk.Base() == off.File { bg.current = blk; ...; dec = nil }`), the function
skips the `if dec != nil { ...; bg.Header = bg.current.header() }` branch, so `Header` is not updated. The
synchronous path (`rd == 1`, or a different target block) does update it.

## How real data gets there

Any multi-block BGZF file read with `rd > 1` and then seeked to the next block (the common case for index-driven
region queries, whose first chunk usually starts in the block after the header).

## Workaround in the port

The port first avoided `Header` and read the BSIZE of the current block from the file. It now uses its own BGZF
reader ([samtools-go/internal/hts/bgzf.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/bgzf.go); `biogo-bgzf-compress-gzip-throughput.md`), which keeps each block's base and
compressed size itself, so the issue does not arise.
