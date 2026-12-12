# samtools fastq: an index format with more indexes than the BC tag holds reads past the tag's end

- Tool: samtools 1.25 `fastq --i1/--i2 --index-format` (bam_fastq.c `output_index`).
- Found by: the slice-3 harness (`fastq_index_files`): the oracle's second index file holds bytes that are not in
  any tag value.

## Minimal input

`data/fastq-single-index-two-formats.sam`: a pair whose BC tag has one index, `BC:Z:ACGTACGT`, followed by an
`MC:Z:5M` tag.

```sh
samtools fastq --i1 i1.fq --i2 i2.fq --index-format 'i*i*' -1 r1.fq -2 r2.fq fastq-single-index-two-formats.sam
cat i2.fq
#  @r1
#  MCN          <- "MC" and the type byte 'Z' of the next tag, read as an index sequence
#  +
#  """
```

## Cause

For `i*` the parser stops at the first non-letter (the NUL that ends the tag value) and then steps over the
separator with `bc = bc_end + 1`, whether or not that byte was a separator. The second `i*` starts after the
NUL: it reads the next tag's bytes, or, when BC is the last tag, memory after the record's data (the harness saw
bytes left there by earlier records). The quality side does the same with QT.

## How confirmed

Confirmed by the lead on the minimal input with samtools 1.25 (oracle build) and with samtools develop 9683f68 (2026-11-26) built against htslib develop c01ee6b: same output.

## Verdict

Bug in samtools: an out-of-bounds read when BC is the record's last tag, and index reads made of tag names
otherwise. Not a security report; the bytes read come from the process's own heap.

## Who writes such data

Runs with one index read demultiplexed into a BC tag, converted with a dual-index format (`i*i*`, also the
default format when `-i` is given with `--index-format i*i*` as the docs suggest), for example in a pipeline that
handles single- and dual-index runs alike.

## Possible fix

Advance past the separator only when the byte at `bc_end` is one (`if (*bc_end) bc_end + 1`), and stop when the
value is exhausted, so a second `i*` yields an empty index (no record written).

## In the ports

Both ports follow the C code inside the record (the next tags' bytes) and read zeros past its end. The 9 corpus
files where BC is the last tag and the C code reads leftover heap bytes differ: `KNOWN_DISCREPANCIES.md`.
