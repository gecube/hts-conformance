# htslib BAQ: x86-64 and arm64 give different results (probaln.c:284)

Proven, 2026-12-14, on a Mac (arm64) and in ubuntu:24.04 containers (linux/amd64 under Rosetta 2, linux/arm64).
This folder keeps the sources, inputs and results; the builds are not kept (`repro/build.zsh` and `oracle/build.sh`
make them again).

**Upstream already has a fix in review: samtools/htslib PR #2222** ("clamp out-of-range phred scores in
probaln_glocal", open since 2026-12-06, head 998aea7; jkbonfield asked for INT_MIN, the author switched to it). It
does not mention the platform difference or this trigger; its author writes that the change "doesn't change what you'd
actually observe today", which is true on x86-64 only. So the upstream action was a comment on #2222, not a new issue:
https://github.com/samtools/htslib/pull/2222#issuecomment-7683497155 (its text: `comment-2222.md`).

## What happens

1. bcftools mpileup (default partial BAQ, `MPLP_REALN_PARTIAL`, bcftools mpileup.c:1392) realigns reads per column in
   `mplp_realn` (mpileup.c:421, `sam_prob_realn` at :549) after the pileup's read-pair overlap adjustment
   (`tweak_overlap_quality`, htslib sam.c:5874) has changed qualities in place: where mates agree, one mate (chosen by
   a hash of the read name) gets quality 0.
2. Read `SYN:6:1101:23882:5943` (flag 83, pos 178275, mate at 178160, isize -266): its first 36 bases are under the
   mate and have quality 0; they contain a run of 18 T's, the same in the reference.
3. In `probaln_glocal` a quality of 0 is an error probability of 1, so the match emission `1 - qual` is 0 wherever the
   base equals the reference. Inside the T run every cell of the band has a zero match emission; the insert states
   cannot carry probability across, because the band (±7) moves on. Row 29 of the forward matrix is exactly 0:
   `s[29] = 0` (dumped: `s[28] = 5.8e-05`, `s[29] = 0`, `s[30..152] = nan`), then `M = 1./s[i-1]` is inf, inf × 0 is
   NaN, and `Pr1` is NaN.
4. `Pr = (int)(Pr1 + .499)` (probaln.c:284) is undefined for NaN (C11 6.3.1.4). gcc 13 emits `cvttsd2si` on x86-64
   (gives INT_MIN) and `fcvtzs` on arm64 (gives 0 for NaN, saturates ±inf).
5. x86-64: INT_MIN is the documented failure value, `sam_prob_realn` (realn.c:239-242) goes to `fail` and returns -4:
   no BAQ, the read keeps its qualities. arm64: 0 is a valid score, BAQ is applied from NaN state: the MAP loop never
   finds `z > max`, so `state[i] = -1` and `q[i] = (int)NaN = 0` for every base; `(state&3) != 0` makes `bq = 0`, and
   the read's qualities all become 0.

Threshold (repro/hp.c, a read identical to the reference with a run of n T's, band 7): a NaN likelihood for
n ≥ 15 = 2·bw+1, whether quality 0 covers only the run or the run and the flank before it; no NaN for n ≤ 14.

## Builds

Containers `ubuntu:24.04` linux/amd64 (Rosetta 2 under OrbStack) and linux/arm64, the same gcc
`13.3.0-6ubuntu2~24.04.2`; htslib/bcftools 1.25 built by `oracle/build.sh` (CFLAGS `-Wall -g -O2 -fvisibility=hidden`,
libdeflate 1.27) into `amd64/oracle/prefix`, `arm64/oracle/prefix`. Mac: Apple clang 21.0.0 (clang-2100.3.34.2).

## 1. Inputs dumped, identical on both architectures

`trace-patch.py` adds an env-gated trace to a copy of htslib (`*/oracle/src/htslib-trace`, bcftools relinked in
`bcftools-trace`). `PROBALN_TRACE=1 bcftools mpileup -r chr1:178000-178600 -q 20 -Q 20 -a AD -I -f synth.fa
synth_M.bam`; traced output == clean output on both.

```
amd64: PROBALN Pr1=-nan Pr=-2147483648 l_ref=157 l_query=151 bw=7 d=0.001 e=0.1
       REALN read=SYN:6:1101:23882:5943 flag=83 pos=178275 mpos=178160 isize=-266 probaln_glocal=-2147483648 -> fail, no BAQ
arm64: PROBALN Pr1=nan Pr=0 l_ref=157 l_query=151 bw=7 d=0.001 e=0.1
       REALN read=SYN:6:1101:23882:5943 flag=83 pos=178275 mpos=178160 isize=-266 probaln_glocal=0 -> BAQ applied
```

The dumped ref/query/qual arrays and all `s[]` values are identical except the printed sign of NaN (`e2e/arrays-*.txt`).

## 2. Standalone repro: htslib's own probaln.c, unmodified

`repro/`: `case.h` (the dumped arrays), `main.c`, `config.h` (empty), `build.zsh <htslib source>`; `mkcopy.py` makes
`probaln_pr1.c`, a copy of probaln.c with one added line that keeps `Pr1` in a global (used only to print Pr1; the
return value printed comes from the unmodified probaln.c).

```
Darwin arm64, Apple clang 21.0.0:  probaln_glocal() = 0, state[0] = -1, q[0] = 0; Pr1 = nan
Linux x86_64, gcc 13.3.0:          probaln_glocal() = -2147483648 (INT_MIN, failure); Pr1 = -nan
Linux aarch64, gcc 13.3.0:         probaln_glocal() = 0, state[0] = -1, q[0] = 0; Pr1 = nan
```

UBSan (`repro/ubsan.zsh`, `-fsanitize=float-cast-overflow`), all three:
`probaln.c:284:14: runtime error: nan is outside the range of representable values of type 'int'` (gcc reports
column 24, and `-nan` on x86-64).

Instructions at probaln.c:284 (`objdump -dl`): Linux x86-64 gcc `cvttsd2si %xmm0,%eax`, Linux arm64 gcc
`fcvtzs w1, d0`, macOS Apple clang `fcvtzs w9, d0`.

## 3. End to end, smallest input

`mini/baq.sam` (2 pairs, 4 reads) + `mini/baq.fa` (500 bp, chr1:178001-178500 of synth.fa), cut by `mini/reduce.py`
(drops pairs while the traced arm64 bcftools still realigns the read with a NaN likelihood). The second pair carries
the 4-base deletion that makes partial BAQ realign the column.

```
bcftools mpileup --no-version -a AD -f baq.fa baq.sam
```

amd64 vs arm64: 76 of 352 records differ (positions 350-425); Mac arm64 == Linux arm64. Excerpt (POS REF ALT, PL:AD):

```
350 T <*>    amd64: 0,6,50:2,0               arm64: 0,3,16:1,0
351 T <*>    amd64: 0,3,37:1,0               arm64: 0,0,0:0,0
382 T G,<*>  amd64: 0,1,25,3,28,27:1,1,0     arm64: 0,3,30:1,0        (and ALT=<*> only on arm64)
425 T <*>    amd64: 0,3,37:1,0               arm64: 0,0,0:0,0
```

Columns before 350 do not differ because partial BAQ realigns at the column with the indel, after earlier columns were
output (the comment in mplp_realn says so).

Whole synthetic sets (`e2e/`; hts-conformance synth_mp.py: 2×151 and 2×101 reads, inserts N(350,70), homopolymers
8-20 bp, 30x; ~199,000 and ~204,000 primary reads):

| | reads with a NaN likelihood | mpileup records differing amd64 vs arm64 |
|---|---|---|
| synth_M, `-q20 -Q20 -a AD -I` | 1 | 111 of 539,322 |
| synth_F, same | 1 | 95 of 509,397 |
| synth_M, same + `-D` (full BAQ) | 21 | 1,445 |
| synth_F, same + `-D` | 26 | 1,683 |

samtools 1.25 `mpileup` (defaults) on the same files: identical on both, 0 reads hit. It runs `sam_prob_realn` when it
reads a record (bam_plcmd.c:515), before the overlap adjustment, so qualities are not 0 there.

bcftools' and samtools' own test BAMs (35 with a FASTA found by name, `scan-tests.txt`): no read with a NaN likelihood.

## 4. develop

htslib develop c01ee6b5986eba4de29a620b15decfccf2fb4d42 (2026-12-11): probaln.c byte-identical to 1.25 (line 284
`Pr = (int)(Pr1 + .499);`, line 419 the `q` cast); realn.c:249-250 the INT_MIN check. bcftools develop
a7a5daf7048ce15c23bb1f06c719b17df16e1c26 (2026-12-12): mpileup.c:549 `sam_prob_realn` in `mplp_realn`. Built both
(`*/dev`): baq.sam gives the same 76 differing records, develop amd64 == 1.25 amd64, develop arm64 == 1.25 arm64; the
standalone repro on develop's probaln.c prints the same three lines as above.

## 5. Fixes tried

`fix/probaln-nan.patch` (own, 3 lines: `if (!(Pr1 + .499 < INT_MAX)) goto fail;` before the cast) and
`fix/pr2222.diff` (PR #2222 at 998aea7: `phred_to_int()` returning INT_MIN at both casts, plus test realn04), each on
htslib 1.25, bcftools relinked:

- standalone repro: INT_MIN on Mac, Linux x86-64 and Linux arm64, both fixes;
- baq.sam, synth_M, synth_F (default and `-D`): arm64 == amd64, and both == unpatched amd64 (x86-64 output unchanged);
- htslib `make check`: own patch 363/363 on both; PR #2222 364/364 on both (realn04 included);
- bcftools 1.25 `make test` on arm64: 2538/2538 with the own patch, with PR #2222, and unpatched (the suite does not
  cover this case).

## 6. Real x86-64 hardware

The x86-64 results above are Rosetta 2. Independent evidence from real x64 runners (GitHub Actions `ubuntu-latest`,
image ubuntu-26.04, apt fetching amd64 packages): samtools-rs conformance against bcftools 1.25 built on the runner,
before samtools-rs switched to x86 cast semantics, failed only BAQ cases: run 49169950255 (c709265),
https://github.com/gecube/samtools-rs/actions/runs/49169950255/job/151258182336 — `mp_I 14/16`, `mp_I_q20 14/16`,
`mp_y 79/82`, `mp_gx 79/82`, `mp_Ou 14/16`, the call_gvcf/call_v cases fed by them, while `mp_I_B` (BAQ off) 16/16
(also run 49158948560, 7e35038). The same port passes on macOS arm64. After the switch (f204acb, `c_int`) Linux
conformance passes (run 49180742508, e2f836a). This shows the runner's bcftools takes the INT_MIN path; it is not a run
of this repro on real x86. jkbonfield's own test in #2222 (clang 21, gcc 16) also shows NaN → INT_MIN.

## Existing reports

- samtools/htslib PR #2222 (above): same casts, trigger there is a reference shorter than `@SQ LN` or a deletion past the
  contig end (MAP branch, line 419).
- htslib #1616 "Change bounds checking in probaln_glocal", #1605 (band width), #578 (N emission): unrelated.
- Search (htslib, bcftools, samtools; probaln, BAQ + arm64/aarch64/apple/M1/x86, INT_MIN, NaN, float-cast-overflow,
  mpileup + arm64): nothing else on this. The search API rate-limited part of the bcftools/samtools queries.

## Files

- `repro/upstream/`: main.c + case.h as in the comment (checked: Mac 0, amd64 INT_MIN, arm64 0)
- `repro/`: main.c, case.h, config.h, mkcopy.py, build.zsh, ubsan.zsh, hp.c; results `result-*.txt`,
  `ubsan-result-*.txt`, `hp-result.txt`
- `mini/`: baq.sam, baq.fa, baq.fa.fai, baq-{amd64,arm64,mac}.vcf, reduce.py
- `fix/`: probaln-nan.patch, pr2222.diff, results `repro-result-*.txt`, `repro-pr2222-*.txt`
- `trace-patch.py`, `e2e/` (traces and arrays; the region and full-set VCFs are not kept, counts above),
  `scan-tests.zsh`, `scan-tests.txt`
- `comment-2222.md`: the comment as posted
