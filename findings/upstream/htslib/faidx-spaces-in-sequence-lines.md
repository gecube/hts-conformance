Title: faidx: a FASTA with spaces inside sequence lines is indexed without error, then fetched wrongly

Found in the same experiment as #2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** `samtools faidx` (and `fai_build`) indexes a FASTA whose sequence lines contain spaces without any message, counting the bases without the spaces, and then `fai_fetch` returns the wrong sequence: the spaces come back as sequence and the same number of real bases is lost. Either the index should be refused, as for lines of different lengths, or the fetch should skip what the index skipped.

```
$ printf '>s1\nAC GT\nAC GT\nAC\n>s2\nACGT\n' > sp.fa
$ samtools faidx sp.fa && cat sp.fa.fai
s1	10	4	4	6
s2	4	23	4	5
$ samtools faidx sp.fa s1
>s1
AC G
AC G
AC
$ samtools faidx sp.fa s1:3-6
>s1:3-6
 GAC
```

`s1` is `ACGTACGTAC` (10 bases, as the index says); the fetch gives `AC GAC GAC`, without the `T`s. The same with htslib develop at c01ee6b through the API:

```c
// Builds a .fai with htslib's fai_build and fetches a sequence and a region.
#include <stdio.h>
#include <stdlib.h>
#include <htslib/faidx.h>

int main(int argc, char **argv) {
    if (fai_build(argv[1]) != 0) { printf("fai_build failed\n"); return 1; }
    faidx_t *fai = fai_load(argv[1]);
    hts_pos_t len;
    char *s = fai_fetch64(fai, "s1", &len);
    printf("s1: \"%s\" (len %lld)\n", s ? s : "(null)", (long long) len);
    free(s);
    s = fai_fetch64(fai, "s1:3-6", &len);
    printf("s1:3-6: \"%s\" (len %lld)\n", s ? s : "(null)", (long long) len);
    free(s);
    fai_destroy(fai);
    return 0;
}
```

```
s1: "AC GAC GAC" (len 10)
s1:3-6: " GAC" (len 4)
```

FASTA has no formal specification, so whether spaces belong there at all is open; such a file can come, for example, from copying sequence that a viewer shows in blocks of ten. What makes it worth a report is that the wrong sequence comes back with no error. samtools and htslib 1.25 from the release tarballs, macOS 27.0.1 arm64. Possibly related: #1799 (fai_retrieve reads whole lines at once); I did not check which version started this.
