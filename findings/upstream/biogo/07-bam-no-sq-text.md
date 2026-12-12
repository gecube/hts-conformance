Title: bam: NewReader fails on a BAM whose header text has no @SQ lines

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Open BAM files with `bam.NewReader`.

### What did you do?

A BAM whose header text is `@CO\tno @SQ lines\n` and whose binary reference list has `chr1` (1000) and `chr2` (500), with one record on `chr2`. samtools reads it:

```
$ samtools view -h --no-PG no-sq-text.bam
@CO	no @SQ lines
@SQ	SN:chr1	LN:1000
@SQ	SN:chr2	LN:500
r1	0	chr2	10	60	4M	*	0	0	ACGT	????
```

### What did you expect to happen?

The reader opens, with the references from the binary list. SAMv1 §4.2: the BAM header has the text and, separately, the reference list that `refID` indexes; nothing requires the text to repeat the list.

### What actually happened?

```
bam.NewReader error: sam: reference already used
```

An empty header text and a text with only `@HD` fail the same way. The error comes from `Header.AddReference` ([sam/header.go#L482](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/sam/header.go#L482)) called while `DecodeBinary` ([sam/parse_header.go#L35](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/sam/parse_header.go#L35)) adds the binary references. Such a file is valid BAM, and htslib reads it.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
