# biogo: `bam.Index.Add` panics on a read that crosses a 16 kb linear-index tile

- Library: github.com/biogo/hts v1.4.5 (`bam.Index.Add` -> `internal.(*Index).Add`, internal/index.go:130-133; the
  same code is on master, commit fca131c8 = v1.4.5).
- Verdict: **bug**. The BAM is valid and sorted; htslib indexes it.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+unexpected+alignment+length`, `+index+panic`, `+bai`).

## Minimal input

`data/biogo-index-tile-boundary.sam` (and the same as BAM, `data/biogo-index-tile-boundary.bam`): one reference,
two sorted, mapped reads; the second (`r2`, POS 16380, `10M`, 0-based [16379, 16389)) starts in linear-index tile 0
and ends in tile 1.

```
@SQ	SN:chr1	LN:100000
r1	0	chr1	100	60	10M	*	0	0	AAAAAAAAAA	*
r2	0	chr1	16380	60	10M	*	0	0	CCCCCCCCCC	*
```

## What happens

The probe reads the BAM with `bam.NewReader` and calls `idx.Add(rec, br.LastChunk())` for every record, as the
package documentation describes:

```
panic: index: unexpected alignment length
github.com/biogo/hts/internal.(*Index).Add(...)  internal/index.go:132
github.com/biogo/hts/bam.(*Index).Add(...)       bam/index.go:55
```

htslib (`samtools index`) writes a valid BAI for the same file (`hts_idx_push` -> `insert_to_l` sets every unset tile
from `beg>>14` to `(end-1)>>14` to the record's offset).

## Why

```go
biv := r.Start() / TileWidth
eiv := r.End() / TileWidth
if eiv == len(ref.Intervals) {
    if eiv > biv {
        panic("index: unexpected alignment length")
    }
    ref.Intervals = append(ref.Intervals, c.Begin)
}
```

`eiv == len(ref.Intervals)` means the read ends in the first tile not yet in the linear index. If an earlier read
already reached tile `eiv-1`, any read that starts in that tile and crosses into the next one has `biv < eiv`, which
is ordinary. The assertion is wrong; appending `c.Begin` (what the branch does next) would be the correct result.

## How real data gets there

Every coordinate-sorted BAM from any aligner (bwa, minimap2, STAR, ...) after `samtools sort`, as soon as the first
read to reach a new 16 kb window starts in the previous window. On the corpus's synthetic `small.bam` (10k reads)
`Add` panics at a spliced read (`35M3347N115M`); on dense data it happens at the first tile boundary.

## Workaround in the port

The port does not use biogo's index: it ports htslib's `hts_idx_push` / `hts_idx_finish` / `idx_save_core`
([samtools-go/internal/hts/index.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/index.go)), which also gives the byte-identical BAI the contract needs (see
`biogo-bai-layout.md`).
