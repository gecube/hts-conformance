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

`Input.Tell` (go/internal/hts/input.go) takes `LastChunk().End`; when `BlockLen() == 0` it reads the BSIZE field of
the current block from the file (`ReadAt` at `base+16`) and returns `(base+BSIZE+1)<<16`. Seeks and reads still go
through biogo's reader. The port does not take the block size from `Reader.Header.Extra`: after `Seek` on a
concurrent reader `Header` can still describe the previous block (`biogo-bgzf-seek-stale-header.md`).
