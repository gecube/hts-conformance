# minibwa: what was sent upstream

- map-exit-code.patch: https://github.com/lh3/minibwa/issues/77#issuecomment-7707387340 (14 December 2026). `minibwa map`
  and `mem` exit 0 when a read file cannot be opened or `-o` cannot be written (bugs 17 and 18 of #77; #69 was closed as
  fixed by #67, which only changed main.c). Still so at master 18bd00a (r429). The patch returns 1 there; checked: both
  cases exit 1, a normal run's SAM is byte-identical to r429's.

Found while porting r429 and not sent, as #77 already lists them: three adjacent reads with one name abort (map-main.c:144,
bug 9), `--kalloc` without a value crashes (bug 13). Not sent for want of a demonstrated effect: a mate-rescued hit's
seed_ratio stays 0 (pe.c:267), so its single-end MAPQ is 0 or 1 before pairing; the pair's min_seed_ratio is taken
before rescue (pe.c:474-476), so it does not zero the pair MAPQ. `index -l` fails on a genome under 8 bases or of 9.
