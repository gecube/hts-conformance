# biogo: `H` (hex) aux values are wrong in both BAM directions

- Library: github.com/biogo/hts v1.4.5 (`sam.Aux`, sam/auxtags.go; `bam.Reader`/`bam.Writer`; master is the same
  commit).
- Verdict: **bug**. SAM §1.5 and §4.2.4: an `H` value is the hex text, in BAM stored as that text, NUL-terminated
  (footnote: "the six-character Hex string 1AE301 represents the byte array [0x1a, 0xe3, 0x1]"). biogo keeps the
  decoded bytes when it parses SAM and the hex text when it reads BAM, but formats both the same way:
  - BAM -> SAM: the hex text is hex-encoded again: `1AE301` prints as `314145333031`; an empty value prints `00`;
  - SAM -> BAM: the decoded bytes are written as the value: htslib then reads three raw bytes `0x1a 0xe3 0x01`.
  SAM -> SAM keeps the bytes but writes them in lower case (`%02x`), which SAM §1.5's `[0-9A-F]` does not allow
  (`ha:H:DEADBEEF` comes out `ha:H:deadbeef`; GAPS.md counts it as the "hex-case" normalization, 21 files).
- Found by: probes/run.py, `samtools-1.25/test/stat/11_target.bam` (`ha:H:DEADBEEF` printed as
  `ha:H:4445414442454546`).
- Upstream: none found (`search/issues?q=repo:biogo/hts+hex`, `+hex+aux`).

## Minimal input

`data/sam-hex-tag.sam` and `data/sam-hex-tag.bam` (`samtools view -b --no-PG`):

```
@SQ	SN:x	LN:10
r1	4	*	0	0	*	*	0	0	A	I	XH:H:1AE301
```

## What happens

```
$ samtools view data/sam-hex-tag.bam | cut -f12
XH:H:1AE301
$ probe bam data/sam-hex-tag.bam | tail -1 | cut -f12          # bam.Reader, sam.Writer
XH:H:314145333031
```

SAM read with `sam.NewReader` and written with `bam.NewWriter` (a 30-line program; the value bytes in the BAM):

```
htslib (samtools view -b):  58 48 48 | 31 41 45 33 30 31 00    "XH" 'H' "1AE301\0"
biogo  (bam.Writer):        58 48 48 | 1a e3 01 00
```

`samtools view` of the biogo BAM prints the tag as `XH:H:` followed by the three raw bytes.

## Why

`sam.ParseAux` stores `Hex(b)` with `b` from `hex.Decode`; the BAM reader copies the BAM bytes (the text) into the
`Aux` unchanged (`case 'Z', 'H':` in bam/reader.go). `Aux.String` hex-encodes `H` values, right for the first,
wrong for the second; the BAM writer writes the `Aux` bytes, right for the second, wrong for the first.

## Who writes such data

`H` tags are rare (the SAM spec's own example, some custom tags such as `ha` in samtools' stats tests). Any value
passing through biogo with one BAM side is corrupted, and a BAM written by biogo from SAM is not readable as hex by
htslib.

## Workaround in a port

Convert `H` values at the boundary: after a BAM read, hex-decode the `Aux` value; before a BAM write, hex-encode it.

## Workaround in the Go port

The Go port does not use `sam.Aux` for output: it formats records from the raw BAM bytes ([samtools-go/internal/hts/format.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/format.go),
a port of `sam_format_aux1`), so `H` values are printed as stored, and BAM output copies the record bytes. Marked
`// findings/biogo-hex-tag.md`.
