# Known discrepancies

Where noodles, bíogo/hts or the platform behave differently from htslib/samtools 1.25 and we chose **not** to file an
issue: the spec allows the difference, it is already reported upstream, or it is a property of the platform. Each row
says how the ports deal with it. The details and minimal inputs are in `findings/`.

| # | Where | What differs | htslib / samtools | Why not filed | In the ports | Details |
|---|---|---|---|---|---|---|
| 1 | noodles-vcf 0.98 | The writer turns `,` inside a `Number=1` String into `%2C`, whatever `##fileformat` says | Writes the comma as it is | VCF 4.1/4.2 already forbid a comma in an INFO value except between list items (VCFv4.2.tex L186); 4.3+ allows the encoding | Not used yet (VCF comes in slice 4) | `findings/noodles-vcf-percent-encoding.md` |
| 2 | noodles-bam 0.100 | BAI bins written in descending id order | Bins in khash order | The spec does not fix the order; queries are the same | rs builds its own BAI with a port of htslib's khash, so the bytes match | `findings/noodles-bai-bin-order.md` |
| 3 | noodles-sam 0.95 | `f` and `B:f` printed with the shortest round-trip digits | `%g` (and `kputd` for `B:f`) | Same value; the spec does not fix the text | rs formats through libc `snprintf` | `findings/noodles-sam-float-format.md` |
| 4 | noodles-bgzf 0.54 | After the read that meets EOF, `virtual_position()` points past the EOF block | `bgzf_tell` stays at the EOF block start | Not covered by the spec | rs passes the offset taken after the last record to the index builder ([`samtools-rs/src/cmds.rs`](https://github.com/gecube/samtools-rs/blob/main/src/cmds.rs), `build_index`) | `findings/noodles-bgzf-eof-virtual-position.md` |
| 5 | noodles-sam 0.95 | `Programs::add` adds one @PG per chain end (also isolated programs), named `<id>-<prev>`, PP last | One @PG, `samtools.N`, PP before VN/CL | The spec allows any chaining and naming (the panic on a dangling PP is filed: noodles#531) | rs ports htslib's header code (`hrecs.rs`) | `findings/noodles-sam-programs-add.md` |
| 6 | bíogo/hts 1.4.5 | `bam.WriteIndex`: bins in numeric order, adjacent chunks not merged, offsets not normalised | khash order, merged chunks | Spec-allowed (the tile bugs are filed: biogo#172) | go builds its own BAI (htslib's indexer + khash port) | `findings/biogo-bai-layout.md` |
| 7 | bíogo/hts 1.4.5 | `f`/`B:f` printed with the shortest round-trip digits, `+Inf`/`NaN` | `%g` | Spec-allowed | go ports C's `%g` (including the macOS tie quirk, row 13) | `findings/biogo-sam-float-format.md` |
| 8 | bíogo/hts 1.4.5 | At the end of a block the virtual offset is `(block, length)` | `(next block, 0)` | Both address the same byte | go uses its own BGZF reader | `findings/biogo-bgzf-virtual-offset-block-end.md` |
| 9 | bíogo/hts 1.4.5 | A BGZF block whose ISIZE is wrong is an error | ISIZE ignored, only the CRC checked | bíogo is the stricter and spec-conformant one | go's own BGZF reader follows htslib | `findings/biogo-bgzf-isize-mismatch.md` |
| 10 | bíogo/hts 1.4.5 | `fai.NewIndex` keeps a record with no sequence lines, length 0 | Leaves it out | FASTA has no spec | go ports htslib's faidx | `findings/biogo-fai-empty-record.md` |
| 11 | bíogo/hts 1.4.5 | `fai.NewIndex` fails on FASTA lines of 64 KiB or more | Reads them | Known upstream: biogo#169 (closed) | go ports htslib's faidx | `findings/biogo-fai-long-lines.md` |
| 12 | bíogo/hts 1.4.5 | BGZF decompression about 3.4x slower than htslib with libdeflate on one thread | — | Known upstream: biogo#124 | go has its own BGZF over klauspost/compress | `findings/biogo-bgzf-compress-gzip-throughput.md` |
| 13 | macOS 27 libc | `printf("%g")` keeps trailing zeros when an integer is rounded to even at an exact tie (`5312405.0` -> `5.31240e+06`) | samtools on macOS prints what libc gives; on glibc the zeros go | Reported to Apple through Feedback Assistant (12 Dec 2026) | Both ports match samtools **on macOS** (rs calls libc, go reproduces the quirk); on Linux they would differ from samtools there | `findings/upstream/apple-printf-g-ties.md` |
| 14 | noodles-bgzf 0.54 | A file cut inside a block header reads as a clean end of stream | Error, exit 1 | Known upstream: noodles#464 | rs counts the bytes it hands to noodles and raises an error when EOF comes before the blocks it decoded account for them ([`samtools-rs/src/hts.rs`](https://github.com/gecube/samtools-rs/blob/main/src/hts.rs)) | `findings/noodles-bgzf-truncated-header-eof.md` |
| 15 | noodles-cram 0.104 | MD/NM, unmapped MAPQ, missing names, missing quality differ from htslib | — | Known upstream: noodles#516, #474 | CRAM not ported yet (slice 6) | `findings/GAPS.md` |

## Filed upstream

- htslib: [#2234](https://github.com/samtools/htslib/issues/2234) (threaded header read hangs on a truncated BAM, with a tested patch), [#2235](https://github.com/samtools/htslib/issues/2235) (VCF 4.4 `/.` written as `.`), [#2236](https://github.com/samtools/htslib/issues/2236) (faidx with spaces in sequence lines).
- bíogo/hts: [#171](https://github.com/biogo/hts/issues/171) (umbrella) and #172–#180.
- noodles: [#528](https://github.com/zaeleus/noodles/issues/528) (umbrella) and #529–#536.
- GenACGT: [PR #1](https://github.com/Okungurov/GenACGT/pull/1) (README minimum macOS, engine tests in CI); issues [#2](https://github.com/Okungurov/GenACGT/issues/2) (flagstat hang), [#3](https://github.com/Okungurov/GenACGT/issues/3) (signals to reaped PIDs), [#4](https://github.com/Okungurov/GenACGT/issues/4) (orphaned tools), [#5](https://github.com/Okungurov/GenACGT/issues/5) (the RAM guard takes over a pause the person asked for), [#6](https://github.com/Okungurov/GenACGT/issues/6) (a second brew upgrade after Check for Updates during an install), with tested patches for #3–#6.
- Apple: Feedback Assistant report on `%g` (row 13).

`findings/upstream/*/FILED.md` map each draft to its issue.
