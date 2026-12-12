# biogo: BAI written by `bam.WriteIndex` is not byte-identical to htslib's

- Library: github.com/biogo/hts v1.4.5 (`bam.Index.Add`, `bam.Index.MergeChunks`, `bam.WriteIndex`).
- Verdict: **difference the SAM spec allows** (SAMv1 §5.2 "The BAI index format for BAM files" fixes the fields, not
  the order of bins nor how chunks are split), but it rules out `samtools index` byte-identity, which the contract
  (`index_o`, `index_threads`, `index_inplace`) requires.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+bai`, `+index+order`).

Three independent differences, each shown on a minimal input. (Indexing most real BAMs with biogo panics first; see
`biogo-index-tile-boundary-panic.md`.)

## 1. Adjacent chunks of a bin are not merged

Input: `data/biogo-bai-chunks.sam` (made BAM with `samtools view -b --no-PG`): two reads in bin 4681 of chr1, one
on chr2, one unplaced read.

```
@SQ	SN:chr1	LN:100000
@SQ	SN:chr2	LN:100000
r1	0	chr1	100	60	10M	*	0	0	AAAAAAAAAA	*
r2	0	chr1	200	60	10M	*	0	0	CCCCCCCCCC	*
r3	0	chr2	300	60	10M	*	0	0	GGGGGGGGGG	*
u1	4	*	0	0	*	*	0	0	TTTTTTTTTT	*
```

htslib, bin 4681 of chr1: one chunk `[0x630000, 0x630074)`. biogo: two chunks `[0x630000, 0x63003a)` and
`[0x63003a, 0x630074)`: `Add` only extends a chunk whose end is strictly greater than the new chunk's begin, so
records that follow each other exactly start new chunks. htslib's `hts_idx_push` keeps one open chunk per bin run and
`compress_binning` merges chunks that start in the same BGZF block. Calling `idx.MergeChunks(index.Adjacent)` before
`WriteIndex` removes this difference on this input.

## 2. Bins are written in numeric order, htslib writes them in hash-table order

Input: `data/biogo-index-bin-order.sam` / `.bam`: seven 10M reads on chr1 at 100, 20000, 40000, ... 120000 (each
inside one 16 kb window, so biogo does not panic).

```
htslib  bins: [4688, 37450, 4681, 4682, 4683, 4684, 4685, 4687]
biogo   bins: [4681, 4682, 4683, 4684, 4685, 4687, 4688, 37450]   (after MergeChunks(index.Adjacent))
```

htslib's `idx_save_core` walks its klib `khash` (`kh_begin..kh_end`), so the order is the bucket order of an
identity-hashed, quadratic-probing table that has grown and had small bins deleted by `compress_binning`. biogo sorts
bins by number. Readers do not care; bytes differ.

## 3. Chunk ends at a BGZF block end are not normalised

See `biogo-bgzf-virtual-offset-block-end.md`: `bgzf.Reader.LastChunk().End` of the last record of a block is
`(block, block_length)`, htslib's `bgzf_tell` gives `(next_block, 0)`. Chunk ends and the meta pseudo-bin offsets in
a biogo BAI therefore differ from htslib's for every BAM larger than one BGZF block (htslib writers never split a
record across blocks, so every block ends at a record end).

## How real data gets there

Any BAM: these are layout choices, not data properties.

## Workaround in the port

[samtools-go/internal/hts/khash.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/khash.go) ports klib's khash (`kh_put`, `kh_resize`, `kh_del`, `kh_get`) and [samtools-go/internal/hts/index.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/index.go)
ports `hts_idx_push`, `hts_idx_finish` (`update_loff`, `compress_binning`) and `idx_save_core`; offsets come from
the port's htslib-style `Tell` ([samtools-go/internal/hts/input.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/input.go)). The result is byte-identical to `samtools index` on all
indexed corpus files, with and without `-@`.
