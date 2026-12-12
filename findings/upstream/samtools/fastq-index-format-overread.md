Title: fastq: --index-format with more indexes than the BC tag holds reads past the end of the tag

Found in the same experiment as samtools/htslib#2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** with `--index-format 'i*i*'` and a BC tag that holds one index, `output_index` steps over the NUL that ends the tag (`bc = bc_end + (len==0)`) and parses the second index from the bytes after it: the next tag, or, when BC is the last tag, whatever follows the record's data in memory. The second index file gets reads made of those bytes.

```
$ printf '@SQ\tSN:c1\tLN:200\nr1\t77\t*\t0\t0\t*\t*\t0\t0\tACGTACGTAC\tIIIIIIIIII\tBC:Z:ACGTACGT\tMC:Z:5M\nr1\t141\t*\t0\t0\t*\t*\t0\t0\tACGTACGTAC\tIIIIIIIIII\tBC:Z:ACGTACGT\tMC:Z:5M\n' > idx.sam
$ samtools fastq --i1 i1.fq --i2 i2.fq --index-format 'i*i*' -1 r1.fq -2 r2.fq idx.sam
$ cat i2.fq
@r1
MCN
+
"""
```

`MCN` is the next tag's name `MC` and its type byte `Z`. With BC as the last tag the same code reads past the end of `b->data`; in our runs that gave bytes left there by earlier records, different from run to run of the corpus.

A possible fix: step over the separator only when there is one, in both the `n` and the `i` case:

```c
bc = bc_end + (len==0 && *bc_end);
if (qt)
    qt = qt_end + (len==0 && *qt_end);
```

A missing second index then has length 0, and `write_index_rec` writes no record for it. With this change to samtools 1.25, `i2.fq` above is empty, and a BC tag with two indexes (`BC:Z:ACGT-TTGG`) still gives `ACGT` and `TTGG`. We did not run samtools' test suite with it.

samtools 1.25 from the release tarball and samtools develop at 9683f68 (with htslib develop at c01ee6b) give the same; macOS 27.0.1 arm64.
