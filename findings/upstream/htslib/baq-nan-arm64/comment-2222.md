On "the patch doesn't change what you'd actually observe today": that holds on x86-64, but not on arm64. There the cast at probaln.c:284 gives 0 for NaN, not INT_MIN, and `bcftools mpileup` with default options reaches it, so today the same input gives different mpileup output on x86-64 and arm64. This PR changes the arm64 output to match x86-64, so it may be worth a line in NEWS. As in #2234, this was found and checked with Claude Opus 5.5 on my Mac while porting bcftools mpileup; I reviewed the results.

**TL;DR**

- **arm64 gives 0, not INT_MIN.** gcc 13.3 and Apple clang 21 compile `(int)(Pr1 + .499)` to `fcvtzs` on arm64, which returns 0 for NaN (x86-64 `cvttsd2si` returns INT_MIN). For a read with a NaN likelihood, `sam_prob_realn` takes the failure path on x86-64 and applies BAQ on arm64; BAQ computed from NaN (`state = -1`, `q = 0`) sets every base quality of that read to 0.
- **How mpileup gets a NaN likelihood:** partial BAQ realigns reads after the read-pair overlap adjustment has set one mate's qualities to 0. Quality 0 makes the match emission `1 - qual` zero, so 15 or more quality-0 bases inside a homopolymer (with the default band of 7) make a forward row exactly 0, `1./s[i]` inf and `Pr1` NaN.
- **With this PR (998aea7) on htslib 1.25, arm64 output becomes identical to x86-64 and x86-64 output does not change**, on the example below and on synthetic 30x sets (default options and `-D`); `make check` 364/364 on both.

**How you get there:** paired-end reads whose mates overlap (inserts shorter than twice the read length) over a homopolymer of 15+ bases, with an indel nearby so partial BAQ realigns the column; with `-D`, any such read. On synthetic 30x data (2×151, inserts N(350,70), homopolymers up to 20 bp) that is 1 read per sample with default options (95-111 records differ between the platforms) and 21-26 reads per sample with `-D` (about 1,500 records).

**Impact:** for the same BAM and reference, AD, PL and I16 differ between x86-64 and arm64 machines (Apple silicon, Linux aarch64) over the affected read's length, and an ALT allele can appear on one and not the other (position 382 below). samtools mpileup is not affected this way: it realigns when it reads the record, before the overlap adjustment.

<details><summary>Reproduce (htslib/bcftools 1.25 and develop c01ee6b/a7a5daf)</summary>

`baq.fa`:

```
>ctg
CTGCCCATAGGCTCCCAGTGATAAGCCGTGTCGAACCGGCAAGTGTACTCAAAACTCATC
GACCGGCGGATCCGGCGGCGCACTGAGAGCGTCGGCTGCCAATAAGAAGTAGAGGCCTGG
ACTGTATAGAAAAATGGTTAGATCATTGTGTCAGTGTACGTATTGACATACAATGACACC
GAATGCGCGGATGACGTTAAGCACGTGTCTGCGAGCACGACATCTGCAACGGCTGTTCAA
TGGCGCTCCTGGCGGGCGATCGATCTCCAAAATGGCGGATGTTATGACTTTTTTTTTTTT
TTTTTTCTGGAGGGCCAATGATTTAGTCCAAGACCTGGAGGCCCGTCTGTTGGCGGTTCT
CTCAACCCCAAGTTTTTGCCGTGAGTTTATCATGTTATCGTCGGCTTAACTGAGCTATAT
ACCCTCCGCAAGCTATGTTCCTATGGTGGAAATATCCCCTTCTCATACTTGGTACATAAG
AATAGCAATAGTTTAACCAA
```

`baq.sam`:

```
@HD	VN:1.6	SO:coordinate
@SQ	SN:ctg	LN:500
@RG	ID:rg	SM:s
SYN:32:1107:17353:31247	163	ctg	74	60	101M	=	304	335	GGCGGCGCACTGAGAGCGTCGGCTGCCAATAAGAAGTAGAGGCCTGGACTGTATAGAAAAATGGTTAGATCATTGTGTCAGTGTACGTATTGACATACAAT	DFHC@GJDHEIHEHFFCJCECJCBCGGBFDJBIEGDFA=FCBCG=BC>D<DB>A:E@@CCC?CDAF>?FAGE=>D=I:>;::?CBB@B><BACE<C;AA6:	RG:Z:rg
SYN:6:1101:23882:5943	163	ctg	160	60	151M	=	275	266	GTATTGACATACAATGACACCGAATGCGCGGATGACGTTAAGCACGAGTCTGCGAGCACGACACCTGCAACGGCTGTTCAATGGCGCTCCTGGCGGGCGATCCATCTCCAAAATGGCGGATGTTATGACTTTTTTTTTTTTTTTTTTCTGG	FFFFFF:FFFF:FFFFFF:FFFFFFFF,FF:FFFFFFFFF:FFFFF#FFFFFFFFFFFFFF#F:FFFFFF:FFFFFFFFFFFFFFFFF::FFFFFFFFF,FF#FFFFF,FFFFFFFFFFFFFFFFFFFFFFFF,FFFFFFFFFFFF,FFFF	RG:Z:rg
SYN:6:1101:23882:5943	83	ctg	275	60	151M	=	160	-266	GCGGATGTTATGACTTTTTTTTTTTTTTTTTTCTGGAGGGCCAATGATTTAGTCCAAGACCTGGAGGCCCGTCTGTTGGCGGTTCTCTCAACCCCAAGTTTTTGCCGGGAGTTTATCATGTTATCGACGGCTTAACTGAGCTATATACCCT	F,FFFFFFFFFFFF:FFFFFFFFFFF:FFFFFFFFFFFFFFFFFFFFFFFFF,F:FF:FFF:FFFFFFFF,FFFFFFFFFFFFFFF:FFFFFF:FFFFFFFFFFFFF#FFF,F:F#FFFFF,FFFF#FFFFFFFF:FFFFFFFFFFFFFFF	RG:Z:rg
SYN:32:1107:17353:31247	83	ctg	304	60	47M4D54M	=	74	-335	TTTCTGGAGGGCCAATGATTTAGTCCAAGACCTGGAGGCCCGTCTGTGGTTCTCTCAACCCCAAGTTTTTGCCGTGAGTTTATCATGTTATCGTCGGCTTA	B=A@G??<@<AB<C>J>;=CF<CB>=@<@@@;BBFD>=BE:CDBDBG>>@AF@>@GCC@BCHDCJ>DGBBD@FJ?I@HEIGJHBDEJBGDJIBEJGJGGDH	RG:Z:rg
```

```
samtools faidx baq.fa
bcftools mpileup --no-version -a AD -f baq.fa baq.sam > out.vcf
```

76 of 352 records differ between Linux x86-64 and Linux arm64 (same gcc 13.3.0, Ubuntu 24.04; x86-64 under Rosetta 2); macOS arm64 matches Linux arm64. For example (POS REF ALT PL:AD):

```
351 T <*>    x86-64: 0,3,37:1,0              arm64: 0,0,0:0,0
382 T G,<*>  x86-64: 0,1,25,3,28,27:1,1,0    arm64 (ALT <*>): 0,3,30:1,0
```

`probaln_glocal` alone on that read's inputs (dumped from `sam_prob_realn`): x86-64 returns INT_MIN, arm64 returns 0; `Pr1` is NaN on both; `s[28] = 5.8e-05`, `s[29] = 0`, NaN from row 30 on. With `-fsanitize=float-cast-overflow`: `probaln.c:284:14: runtime error: nan is outside the range of representable values of type 'int'`.

`case.h`:

```c
/* Inputs of probaln_glocal() for read SYN:6:1101:23882:5943 (flag 83, pos 178275), as htslib 1.25 sam_prob_realn()
   passes them inside bcftools 1.25 mpileup after the read-pair overlap adjustment; conf: d=0.001 e=0.1 bw=7. */
static const uint8_t ref[157] = {0,3,2,2,1,2,2,0,3,2,3,3,0,3,2,0,1,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,1,3,2,2,0,2,2,2,1,1,0,0,3,2,0,3,3,3,0,2,3,1,1,0,0,2,0,1,1,3,2,2,0,2,2,1,1,1,2,3,1,3,2,3,3,2,2,1,2,2,3,3,1,3,1,3,1,0,0,1,1,1,1,0,0,2,3,3,3,3,3,2,1,1,2,3,2,0,2,3,3,3,0,3,1,0,3,2,3,3,0,3,1,2,3,1,2,2,1,3,3,0,0,1,3,2,0,2,1,3,0,3,0,3,0,1,1,1,3,1,1,2};
static const uint8_t query[151] = {2,1,2,2,0,3,2,3,3,0,3,2,0,1,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,3,1,3,2,2,0,2,2,2,1,1,0,0,3,2,0,3,3,3,0,2,3,1,1,0,0,2,0,1,1,3,2,2,0,2,2,1,1,1,2,3,1,3,2,3,3,2,2,1,2,2,3,3,1,3,1,3,1,0,0,1,1,1,1,0,0,2,3,3,3,3,3,2,1,1,2,2,2,0,2,3,3,3,0,3,1,0,3,2,3,3,0,3,1,2,0,1,2,2,1,3,3,0,0,1,3,2,0,2,1,3,0,3,0,3,0,1,1,1,3};
static const uint8_t qual[151] = {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,37,37,37,37,37,37,37,37,37,37,37,37,37,37,37,37,11,37,25,37,37,25,37,37,37,25,37,37,37,37,37,37,37,37,11,37,37,37,37,37,37,37,37,37,37,37,37,37,37,37,25,37,37,37,37,37,37,25,37,37,37,37,37,37,37,37,37,37,37,37,37,2,37,37,37,11,37,25,37,2,37,37,37,37,37,11,37,37,37,37,2,37,37,37,37,37,37,37,37,25,37,37,37,37,37,37,37,37,37,37,37,37,37,37,37};
```

`main.c`:

```c
#include <stdio.h>
#include <stdint.h>
#include "htslib/hts.h"
#include "case.h"   /* ref[], query[], qual[]: one read's inputs as sam_prob_realn() passes them */
#define N(a) ((int)(sizeof(a) / sizeof((a)[0])))
int main(void) {
    probaln_par_t conf = { 0.001f, 0.1f, 7 };   /* as sam_prob_realn() sets them for this read */
    int state[N(query)]; uint8_t q[N(query)];
    printf("probaln_glocal() = %d\n", probaln_glocal(ref, N(ref), query, N(query), qual, &conf, state, q));
    return 0;
}
```

```
cc -O2 -I. -I$HTSLIB main.c $HTSLIB/probaln.c -lm && ./a.out    # $HTSLIB: a configured htslib 1.25 or develop tree
```

x86-64: `probaln_glocal() = -2147483648`; arm64 (Linux gcc 13.3, macOS clang 21): `probaln_glocal() = 0`.

</details>

