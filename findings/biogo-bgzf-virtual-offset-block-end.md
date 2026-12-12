# biogo: `bgzf.Reader` reports the end of a block as `(block, length)`, htslib as `(next block, 0)`

- Library: github.com/biogo/hts v1.4.5, package `bgzf` (`Reader.LastChunk`, `Reader.Read`).
- Verdict: **difference the SAM spec allows** (SAMv1 §4.1.1 "Random access": a virtual offset is
  `coffset<<16 | uoffset`; both values address the same position). It matters wherever offsets are compared or
  written: BAI chunk ends and linear index entries, and htslib's iterator, which compares `bgzf_tell` after each
  record with the chunk end.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+LastChunk`, `+virtual+offset`).

## Minimal input

Any BAM larger than one BGZF block; e.g. the corpus's `synth/small.bam` (htslib writers flush a block before a record
that would not fit, so every block ends exactly at a record end). Probe: read with `bam.NewReader(f, 1)` and print
`LastChunk()` per record:

```
r2712	307:64747	307:65029      <- last record of the block at 307 (65029 bytes uncompressed)
r1987	43932:0	43932:443      <- first record of the next block
```

htslib's `bgzf_read` moves `block_address` to the next block as soon as a block is consumed, so `bgzf_tell` after
`r2712` is `43932<<16 | 0`; `samtools index` stores that value as the chunk end / next chunk start.

## Workaround in the port

The port first took biogo's `LastChunk().End` and, when `BlockLen() == 0`, read the BSIZE of the current block from
the file to return `(base+BSIZE+1)<<16` (not from `Reader.Header.Extra`, which can be stale after `Seek`:
`biogo-bgzf-seek-stale-header.md`). It now uses its own BGZF reader ([samtools-go/internal/hts/bgzf.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/bgzf.go),
`biogo-bgzf-compress-gzip-throughput.md`), whose `Tell` is htslib's `bgzf_tell`: `(next block, 0)` at a block end.
Marked `// findings/biogo-bgzf-virtual-offset-block-end.md`.
