# biogo: the SAM header is rewritten on read: `@CO` cut at the first TAB, `UR` turned into a `file:` URL, `SO:unknown` added

- Library: github.com/biogo/hts v1.4.5 (`sam.Header.UnmarshalText`, sam/parse_header.go; `Header.MarshalText`;
  master is the same commit). Both `sam.NewReader` and `bam.NewReader` go through it.
- Verdict:
  - `@CO`: **bug**, data loss. SAM §1.3: header lines match `/^@CO\t.*/`; the comment is everything after the first
    TAB, TABs included. biogo keeps only the first TAB-separated field.
  - `UR`: **bug**, data change. Any value whose scheme is not `http` or `ftp` gets the scheme `file`
    (parse_header.go:277): `https://example.org/ref.fa.gz` becomes `file://example.org/ref.fa.gz`, a relative path
    `ref.fa` becomes `file://ref.fa` (host `ref.fa`, no path), `/data/ref.fa` becomes `file:///data/ref.fa`. htslib
    and samtools use UR to find a CRAM reference.
  - `SO:unknown` added to an `@HD` without SO: **difference** (SAM §1.3 gives `unknown` as the default; htslib keeps
    the line as it was).
  - Header lines and fields come out grouped by kind (HD, SQ, RG, PG, CO) and with standard tags first: difference.
- Found by: probes/run.py: `htslib-1.25/test/xx#rg.sam` (`@CO\tother\theaders` -> `@CO\tother`),
  `htslib-1.25/test/no_hdr_sq_1.expected.sam`, `samtools-1.25/test/dat/sample.sam`; UR in 11 files, SO in 30.
- Upstream: biogo/hts#2 (closed 2015) produced the current `if Scheme != "http" && Scheme != "ftp" { Scheme = "file" }`;
  nothing on https, relative paths or `@CO` (`search/issues?q=repo:biogo/hts+URI`, `+url`, `+header+comment`,
  `+SO+unknown`).

## Minimal input

`data/sam-header-rewrites.sam`:

```
@HD	VN:1.6
@SQ	SN:a	LN:10	UR:https://example.org/ref.fa.gz
@SQ	SN:b	LN:10	UR:ref.fa
@SQ	SN:c	LN:10	UR:/data/ref.fa
@CO	sample	A1	lane 2
```

## What happens

htslib (`samtools view -H --no-PG`) and noodles print the five lines unchanged. biogo (`sam.NewReader`, then
`sam.NewWriter`):

```
@HD	VN:1.6	SO:unknown
@SQ	SN:a	LN:10	UR:file://example.org/ref.fa.gz
@SQ	SN:b	LN:10	UR:file://ref.fa
@SQ	SN:c	LN:10	UR:file:///data/ref.fa
@CO	sample
```

The same happens to a BAM's header text (`bam.NewReader`): a `@CO first\tsecond\tthird` line comes back as
`@CO first`.

## Who writes such data

`@CO` lines with TABs: any tool or user adding free-text comments (`samtools reheader`, pipeline provenance lines);
the htslib test suite has several. `UR` with `https:` or a relative path: `samtools dict -u <URI>` writes whatever URI it is given (an
`https:` reference store, say), and pipelines that write their own @SQ lines record paths as given; `samtools dict`
without `-u` writes `file://` URLs, which survive. A biogo-based tool that copies headers corrupts the others.

## Workaround in a port

Keep the original header text (read it separately, or for BAM from the binary header) and write it instead of
`Header.MarshalText`; use biogo's `Header` only for reference lookups.

## Workaround in the Go port

The Go port decodes the BAM header itself ([samtools-go/internal/hts/header.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/header.go), a port of `bam_hdr_read` +
`sam_hdr_sanitise`) and writes the stored text byte for byte, or htslib's rebuilt text when the header was parsed
(adding `@PG`); biogo's `sam.Header` is not used.
