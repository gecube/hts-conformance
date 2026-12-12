Title: sam, bam: H aux values are written to and read from BAM as raw bytes instead of a hex string

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Convert SAM to BAM with `sam.NewReader` and `bam.NewWriter`, and read BAM with `bam.NewReader`, for records with an `H` (hex byte array) tag.

### What did you do?

`XH:H:1AE301` in a SAM record, read with `sam.NewReader` and written with `bam.NewWriter`; and the same SAM converted by samtools (`samtools view -b`), read with `bam.NewReader`, printing each aux field with `Aux.String()`.

### What did you expect to happen?

The BAM spec (SAMv1 §4.2.4) stores `H` like `Z`: the hex digits as a NUL-terminated string, `58 48 48 31 41 45 33 30 31 00` for `XH:H:1AE301`. Reading it back should give `XH:H:1AE301`.

### What actually happened?

Writing: bíogo stores the decoded bytes, `58 48 48 1a e3 01 00`; `samtools view` of that BAM prints `XH:H:` followed by the three raw bytes.

Reading samtools' BAM: `Aux.String()` gives `XH:H:314145333031`, the hex digits encoded as hex again.

So an `H` tag does not survive a round trip through BAM in either direction between bíogo and htslib.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
