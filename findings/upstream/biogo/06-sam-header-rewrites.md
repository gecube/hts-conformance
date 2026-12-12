Title: sam: header is rewritten on read: @CO cut at the first TAB, UR turned into a file: URL, SO:unknown added

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Read and write SAM/BAM headers unchanged with `sam.NewReader` / `bam.NewReader` and `sam.NewWriter`.

### What did you do?

```
@HD	VN:1.6
@SQ	SN:a	LN:10	UR:https://example.org/ref.fa.gz
@SQ	SN:c	LN:10	UR:/data/ref.fa
@CO	sample	A1	lane 2
```

read with `sam.NewReader` and written with `sam.NewWriter`.

### What did you expect to happen?

The four lines unchanged, as `samtools view -H --no-PG` prints them. SAMv1 §1.3: an `@CO` line is `@CO` followed by a TAB and any text, TABs included.

### What actually happened?

```
@HD	VN:1.6	SO:unknown
@SQ	SN:a	LN:10	UR:file://example.org/ref.fa.gz
@SQ	SN:c	LN:10	UR:file:///data/ref.fa
@CO	sample
```

The `@CO` text after the first TAB is lost, the `UR` values are parsed as URLs ([sam/parse_header.go#L273](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/sam/parse_header.go#L273)) and written back with a `file:` scheme (an `https:` URL becomes `file://example.org/...`), and `SO:unknown` is added. The same happens to a BAM's header text through `bam.NewReader`. Any `@CO` text after a TAB is lost in a plain read-write pass.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
