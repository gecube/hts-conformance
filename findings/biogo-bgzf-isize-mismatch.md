# biogo: a BGZF block whose ISIZE disagrees with its data is an error; htslib ignores ISIZE

- Library: github.com/biogo/hts v1.4.5, package `bgzf` (`Reader` decodes each member with `compress/gzip`, which
  checks CRC32 and ISIZE and returns `gzip: invalid checksum` on either mismatch).
- Verdict: **difference; biogo is the stricter and the spec-conformant one.** SAMv1 §4.1 defines ISIZE as the
  length of the uncompressed data and RFC 1952 §2.3.1 as the size of the original input; htslib's `inflate_block` /
  `bgzf_uncompress` (bgzf.c) check only the CRC32 (with libdeflate and with zlib), never ISIZE, and use the length
  the inflater produced.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+isize`, `+checksum`, `+crc`).

## Minimal input

`data/biogo-bgzf-isize-mismatch.bam`: `data/biogo-index-tile-boundary.bam` with the ISIZE of its record block (the
member at file offset 92) changed from 116 to 117; deflate data and CRC32 untouched.

```
$ samtools view biogo-bgzf-isize-mismatch.bam        # exit 0
r1	0	chr1	100	60	10M	*	0	0	AAAAAAAAAA	*
r2	0	chr1	16380	60	10M	*	0	0	CCCCCCCCCC	*
$ probe (bam.NewReader + Read)                      # gzip: invalid checksum, no records
$ gzip -t biogo-bgzf-isize-mismatch.bam              # gzip: invalid compressed data--length error
```

On a larger file (the corpus's `synth/small.bam` with one ISIZE flipped in its third block) `samtools view`, `view -c`,
`flagstat`, `idxstats` and `index` succeed; the port stops at that block with exit 1, having printed only the
records before it.

## How real data gets there

Only through corruption or a broken BGZF writer; no known tool writes a wrong ISIZE. htslib's leniency means such
files pass `samtools quickcheck` and every `samtools` command.

## Workaround in the port

None: the port reads BGZF through biogo and reports the error (exit 1), where samtools exits 0. Matching htslib would
need a BGZF block decoder that skips the ISIZE check, i.e. not `compress/gzip`.
