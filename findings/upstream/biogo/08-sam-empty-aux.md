Title: sam: empty Z and H aux values are rejected, an empty B array panics

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Read SAM records with `sam.NewReader`.

### What did you do?

Three records, one tag each:

```
r1	4	*	0	0	*	*	0	0	A	I	Zn:Z:
r2	4	*	0	0	*	*	0	0	A	I	Hn:H:
r3	4	*	0	0	*	*	0	0	A	I	Bc:B:C
```

### What did you expect to happen?

All three read, as samtools reads them. SAMv1 §1.5 allows an empty value for each: `Z` is `[ !-~]*`, `H` is `([0-9A-F][0-9A-F])*`, and `B` is a subtype with zero or more values.

### What actually happened?

```
Zn:Z:    error: sam: invalid aux tag field: "Zn:Z:"
Hn:H:    error: sam: invalid aux tag field: "Hn:H:"
Bc:B:C   panic: runtime error: index out of range [1] with length 1
```

The panic is in the `case 'B':` branch of the aux parser ([sam/auxtags.go#L195](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/sam/auxtags.go#L195)), which reads the comma after the subtype without checking the length. samtools' own test data has empty `ML:B:C` arrays (test/fixmate/mod_*.sam), for reads with base-modification tags and no calls.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
