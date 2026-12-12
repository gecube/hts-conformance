# Status (12 December 2026)

## Slice 1: view, index, idxstats, flagstat, quickcheck

Harness, 24 cases x 788 corpus files (19,016 comparisons; the oracle checked against itself first: 19,016/19,016):

| Port | Result | Code | Library use |
|---|---|---|---|
| rs (noodles 0.121: bgzf 0.54 with libdeflate, bam 0.100, sam 0.95, csi 0.64) | 19,016/19,016 | 3,927 lines | BGZF and BAI reading from noodles; records, SAM formatting, regions, iterator, BAI building (khash order) ported from htslib |
| go (biogo/hts v1.4.5) | 19,016/19,016 | 4,640 lines | BGZF from biogo; records, SAM formatting, C `%g`, header, regions, iterator, BAI building (khash port) ported from htslib |

BAI output is byte-identical to htslib's in both ports. Known divergence: go exits 1 on a BGZF block with a wrong ISIZE,
where samtools exits 0 (biogo checks ISIZE, htslib only the CRC; findings/biogo-bgzf-isize-mismatch.md).
Neither port adds a `@PG` line in every path yet, reads SAM/CRAM input, or writes CSI.

Two pieces are not pure Rust in rs: deflate goes through libdeflate (C, via noodles-bgzf's feature; the pure-Rust
zlib-rs backend was 1.2-1.8x slower), and `%g` goes through libc `snprintf`, because macOS libc's `%g` keeps a trailing
zero on exact ties (`printf("%g", 5312405.0)` gives `5.31240e+06`; C requires `5.3124e+06`). go reimplements that
macOS behaviour, so its output matches samtools on macOS, not on Linux.

## Speed (harness/bench.py, synth_big: 187 MB, 1M reads; wall median of 3 / CPU user+sys / peak RSS)

```
command               -@            c wall/cpu/rss           rs wall/cpu/rss           go wall/cpu/rss
view -h (SAM out)      1        0.53s/ 0.52s/   2M   0.55s/ 0.53s/   3M (1.04x)   0.35s/ 2.30s/  16M (0.66x)
view -h (SAM out)      4        0.14s/ 0.61s/  14M   0.10s/ 0.71s/  10M (0.71x)   0.35s/ 2.28s/  16M (2.50x)
view -b (BAM out)      1        3.00s/ 2.94s/   4M   3.15s/ 3.08s/   4M (1.05x)   0.90s/ 5.70s/  27M (0.30x)
view -b (BAM out)      4        0.75s/ 3.04s/  13M   0.66s/ 3.17s/   8M (0.88x)   0.76s/ 5.35s/  28M (1.01x)
view -c                1        0.38s/ 0.37s/   2M   0.39s/ 0.38s/   2M (1.03x)   0.35s/ 2.20s/  14M (0.92x)
view -c                4        0.09s/ 0.43s/   5M   0.09s/ 0.44s/   3M (1.00x)   0.36s/ 2.21s/  15M (4.00x)
view region            1        0.11s/ 0.10s/   3M   0.11s/ 0.11s/   4M (1.00x)   0.07s/ 0.46s/  16M (0.64x)
view region            4        0.04s/ 0.12s/  13M   0.02s/ 0.13s/   9M (0.50x)   0.07s/ 0.46s/  16M (1.75x)
index                  1        0.39s/ 0.38s/   3M   0.39s/ 0.38s/   3M (1.00x)   0.36s/ 2.24s/  15M (0.92x)
index                  4        0.09s/ 0.44s/   6M   0.11s/ 0.46s/   4M (1.22x)   0.34s/ 2.16s/  15M (3.78x)
flagstat               1        0.39s/ 0.38s/   2M   0.40s/ 0.38s/   2M (1.03x)   0.37s/ 2.29s/  14M (0.95x)
flagstat               4        0.09s/ 0.43s/   5M   0.09s/ 0.42s/   3M (1.00x)   0.37s/ 2.22s/  14M (4.11x)
```

rs is at C's speed. go decompresses on about 8 goroutines whatever `-@` says, and Go's inflate costs about 5-6x C's
CPU, so with the same `-@ 4` it is 2.5-4x slower in wall time.

## Library findings

findings/GAPS.md (noodles and biogo/hts over htslib's, samtools' and bcftools' test files) and one file per finding.
Checked by the lead on its minimal input: biogo-fai-blank-line, noodles-cram-no-reference-panic.

## Next

Slice 2: sort, cat, reheader, faidx, merge; `view -e` (filter expressions), `-N`, `@PG` lines.
