# biogo: `bgzf` is tied to compress/gzip and is the port's bottleneck

- Library: github.com/biogo/hts v1.4.5, package `bgzf` (`Reader` decodes each member with `compress/gzip`, `Writer`
  encodes with `compress/gzip`; no way to plug in another deflate implementation; master is the same commit).
- Verdict: **gap (performance)**. Output is correct; throughput per core is far below htslib with libdeflate, and
  below what a pure-Go deflate (github.com/klauspost/compress/flate v1.20.5) gives through the same BGZF logic.
- Upstream: biogo/hts#124 "Faster bgzf compression/decompression with libdeflate?" (open since 2018; the maintainer
  would accept a build-tagged cgo libdeflate path, never merged).

## Input

`corpus/data/synth/big.bam`: 186.6 MB BGZF, 1M reads, 282 MB uncompressed (any large BAM shows the same).

## Numbers (macOS arm64, Go 1.27.5, wall/CPU seconds, best of 2, machine shared with other jobs)

Inflating every block once, one core: `compress/flate` (what biogo uses) 1.74 s, klauspost `flate` 1.15 s; htslib's
libdeflate does the whole of `samtools view -c` in 0.41 s CPU.

Commands, with `-@ N` mapped to N decompression workers in both Go builds (biogo: `NewReader(r, max(N,1))`, where 1
is synchronous and N>1 is N decompressors; the port's codec: N workers, 0 synchronous):

| command | -@ | samtools (libdeflate) | Go, biogo `bgzf` | Go, klauspost codec |
|---|---|---|---|---|
| view -c | 0 | 0.46 / 0.41 | 1.95 / 1.92 | 1.26 / 1.28 |
| view -c | 1 | 0.37 / 0.49 | 1.73 / 1.76 | 1.14 / 1.37 |
| view -c | 4 | 0.10 / 0.44 | 0.52 / 1.99 | 0.40 / 1.69 |
| view -h --no-PG | 0 | 0.61 / 0.57 | 2.17 / 2.10 | 1.47 / 1.48 |
| view -h --no-PG | 4 | 0.15 / 0.66 | 0.61 / 2.39 | 0.42 / 1.95 |
| flagstat | 0 | 0.42 / 0.39 | 1.82 / 1.83 | 1.21 / 1.24 |
| flagstat | 4 | 0.10 / 0.46 | 0.54 / 2.02 | 0.46 / 1.97 |
| index | 0 | 0.40 / 0.38 | 1.84 / 1.85 | 1.20 / 1.25 |
| index | 4 | 0.09 / 0.44 | 0.52 / 2.05 | 0.38 / 1.64 |

Writing (`view -b --no-PG -o FILE`, default level): samtools 3.02 / 2.95 (-@ 0), 0.74 / 3.14 (-@ 4), 186.60 MB;
biogo (`gzip.DefaultCompression`, at least one compressor goroutine) 2.67 / 5.24 (-@ 0), 0.97 / 5.91 (-@ 4);
klauspost level 7 (closest to htslib's libdeflate level 7 in size: 186.53 MB) 3.92 / 3.97 (-@ 0, compressing in
the caller), 0.79 / 4.65 (-@ 4).

Decompression dominates every read-only command: with biogo the port needs 4-5x samtools' CPU; with klauspost about
3-4x. Reaching samtools' wall time needs 4+ workers either way.

## Workaround in the port

[samtools-go/internal/hts/bgzf.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/bgzf.go): a BGZF reader and writer over klauspost/compress/flate with htslib's semantics (empty blocks
skipped, CRC32 checked, ISIZE not checked, normalised virtual offsets, read-ahead and compression on `-@ N` workers in
order, records kept within blocks as `bgzf_flush_try` does). biogo's `bgzf` is no longer used. Marked
`// findings/biogo-bgzf-compress-gzip-throughput.md`.
