# noodles-vcf: the writer percent-encodes `,` inside a Number=1 String, also in VCFv4.2 files

- Crate: noodles-vcf 0.98.0 (`vcf::io::Writer::write_variant_record`, both for `RecordBuf` and for the lazy
  `vcf::Record`).
- Verdict: **difference**, and a **bug** for files before VCF 4.3. VCF 4.3 §1.2 introduced percent-encoding ("%2C"
  for `,`) and VCF 4.3 §1.6.1.8 permits commas in INFO values "only as delimiters for lists of values", so writing a
  literal comma of a Number=1 String as `%2C` is what a 4.3+ writer may do. VCF 4.2 has no percent-encoding: a 4.2 reader
  (htslib, bcftools) takes `%2C` literally, so the value changes. htslib passes the text through in every version.
- Found by: probes/run.py, 13 `bcftools-1.25/test/csq/*` files (bcftools csq's `EXP=a|...,b|...` test annotations).
- Upstream: no issue on this. Related, open: zaeleus/noodles#458 ("Writing a parsed record reformats its INFO
  values"). Searched `percent+encoding`, `percent+encode+comma`, `%2C`.

## Minimal input

`data/vcf-comma-in-string.vcf` (VCFv4.2):

```
##INFO=<ID=EXP,Number=1,Type=String,Description="Expected consequence">
##INFO=<ID=LST,Number=.,Type=String,Description="A list">
1	10	.	G	T	.	.	.	EXP=missense|A,synonymous|B;LST=x,y
```

## What happens

```
$ bcftools view --no-version -H data/vcf-comma-in-string.vcf
1	10	.	G	T	.	.	EXP=missense|A,synonymous|B;LST=x,y
$ probe vcf data/vcf-comma-in-string.vcf                  (and PROBE_LAZY=1: the same)
1	10	.	G	T	.	.	EXP=missense|A%2Csynonymous|B;LST=x,y
```

Reading is consistent: noodles reads `EXP` as the single string `missense|A,synonymous|B` (Number=1) and `LST` as the
list `x`, `y`. Only the writer changes the text, and it does so whatever `##fileformat` says.

## Who writes such data

Annotation tools that declare a free-text field `Number=1` and put commas in it: bcftools csq's own test files, and
in practice consequence or HGVS strings, gene lists, free-text descriptions in `Number=1,Type=String` fields of
VCF 4.0-4.2 files. A `bcftools view` port built on the noodles writer turns every such comma into `%2C`.

## Workaround in a port

Write VCF records through the port's own INFO formatter (copy String values verbatim) when the header's file format
is < 4.3, or always, to match bcftools.

## Checked by the lead (12 Dec 2026)

Own program, own input: `EXP=missense|A,synonymous|B` (Number=1 String) comes out as `missense|A%2Csynonymous|B` through RecordBuf and lazy records, in a VCFv4.2 file and in a VCFv4.4 file; bcftools keeps the comma in both. No commits to noodles-vcf/src/io/writer on master since 3 Dec.

## Verdict revised by the lead (12 Dec 2026)

Not filed. VCF 4.1 and 4.2 describe INFO as "String, no whitespace, semicolons, or equals-signs permitted; commas are permitted only as delimiters for lists of values" (VCFv4.2.tex line 186, VCFv4.1.tex line 169), so a literal comma inside a Number=1 String is already invalid there. The writer changing it to %2C alters an invalid value; under the spec this is not a bug. The claim that such values are common was not checked either.
