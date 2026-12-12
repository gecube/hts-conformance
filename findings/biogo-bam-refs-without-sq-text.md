# biogo: a BAM whose text header lacks the `@SQ` lines of its binary reference list cannot be opened

- Library: github.com/biogo/hts v1.4.5 (`bam.NewReader` -> `sam.Header.DecodeBinary`, sam/parse_header.go ->
  `Header.AddReference`, sam/header.go:505; master is the same commit).
- Verdict: **bug**. SAM §4.2: the BAM header carries the plain text (`text`, "Plain header text in SAM") and, separately,
  the reference list (`n_ref`, `name`, `l_ref`) that `refID` indexes; nothing requires the text to repeat it. htslib
  and noodles read such files and synthesize the `@SQ` lines.
- Found by: probes/run.py, `htslib-1.25/test/no_hdr_sq_1.bam` (htslib's own test for this case).
- Upstream: none found (`search/issues?q=repo:biogo/hts+reference+already+used`). biogo/hts#154 (open PR) changes
  `AddReference` for references that are in the text, not this.

## Minimal input

`data/bam-no-sq-text.bam` (133 bytes, built by a short Python script and `bgzip`): header text `@CO\tno @SQ lines\n`,
binary references `chr1` (1000) and `chr2` (500), one record on `chr2`.

## What happens

```
$ samtools view -h --no-PG data/bam-no-sq-text.bam
@CO	no @SQ lines
@SQ	SN:chr1	LN:1000
@SQ	SN:chr2	LN:500
r1	0	chr2	10	60	4M	*	0	0	ACGT	????
$ probe bam data/bam-no-sq-text.bam          # noodles: same records, @SQ synthesized
$ probe-go bam data/bam-no-sq-text.bam       # bam.NewReader
error: sam: reference already used
```

An empty text (`l_text` = 0) and a text with only `@HD` fail the same way.

## Why

`DecodeBinary` builds each binary reference with its index already set (`readRefRecords`:
`&Reference{id: int32(i)}`), then calls `AddReference`. When the text had
an `@SQ` of that name, `AddReference` takes the duplicate path and merges; when it did not, it reaches
`if r.owner != nil || r.id >= 0 { return errUsedReference }`.

## Who writes such data

Programs that build a BAM header through an API without header text (an htslib `sam_hdr_t` filled with
`target_name`/`target_len` only, in tools written against older samtools APIs) and converters that write an empty text.
htslib carries the test file because such BAMs exist.

## Workaround in a port

Before `bam.NewReader`, read the BAM header bytes and, if the text lacks `@SQ` lines, give biogo a reader whose
header text has them prepended (or decode the header yourself and build the `sam.Header` with `sam.NewHeader(text,
refs)`).

## Workaround in the Go port

The Go port decodes the BAM header itself ([samtools-go/internal/hts/header.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/header.go)) and, like `sam_hdr_write`, appends `@SQ`
lines built from the binary reference list when the text has none; biogo's `bam.Reader` is not used.
