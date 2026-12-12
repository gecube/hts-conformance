# biogo: `f` and `B:f` aux values are written with the shortest round-trip digits, not htslib's `%g`

- Library: github.com/biogo/hts v1.4.5 (`bam.Reader` -> `sam.Writer`; aux values formatted by `sam.Aux.String`).
- Found by: the Go port's `samtools view` (SAM output must be byte-identical). GAPS.md has no biogo float class
  because the probe's test files with such values fail earlier in biogo for other reasons (e.g. `auxf#values.sam`:
  empty `Z` value).
- Verdict: **difference the spec allows** for finite values (SAMv1 §1.5: `f` matches
  `[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?`, no rendering required; biogo's is lossless where `%g` rounds to 6
  digits). For infinities and NaN neither side matches the regex; they are spelled differently.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+float+format`, `+NaN`, `+Inf`).

## Minimal input

`data/biogo-sam-float-aux.sam`, as BAM `data/biogo-sam-float-aux.bam` (`samtools view -b --no-PG`):

```
r1 0 chr1 1 60 4M * 0 0 ACGT IIII f1:f:1000000 f2:f:1e+06 f3:f:0.0001 f4:f:123456.7 f5:f:3.14159265 f6:f:1e-05
  f7:f:100000 f8:f:-0 f9:f:inf fa:f:nan fb:f:0.1 fc:f:1000005 Bf:B:f,0.1,1e+06,1000005,123456.7,1e-05,3.14159265,-0
```

| field | samtools 1.25 (macOS) | biogo |
|---|---|---|
| `f4` 123456.7 | `123457` | `123456.7` |
| `f5` 3.14159265 | `3.14159` | `3.1415927` |
| `f9` inf | `inf` | `+Inf` |
| `fa` nan | `nan` | `NaN` |
| `fc` 1000005 | `1.00000e+06` | `1.000005e+06` |
| `Bf` | `0.1,1e+06,1.00000e+06,123457,1e-05,3.14159,-0` | `0.1,1e+06,1.000005e+06,123456.7,1e-05,3.1415927,-0` |
| `f1`-`f3`, `f6`-`f8`, `fb` | `1e+06 1e+06 0.0001 1e-05 100000 -0 0.1` | same |

## htslib vs biogo

htslib prints one `f` with `ksprintf("f:%g")` (libc `%g`, 6 significant digits) and each `B:f` element with
`kputd` (kstring.c: own rounding through `rint()` for 1e-4 <= |x| <= 999999, `%g` outside). biogo's
`samAux.String` (sam/auxtags.go:315-329) formats the `float32` with `fmt`'s `%v`: Go's shortest-digit `%g`, with
Go's spellings `+Inf`/`NaN`.

macOS libc's `%g` keeps trailing zeros for an exact tie rounded to even (1000005 -> `1.00000e+06`; glibc prints
`1e+06`), so samtools itself renders such values differently per platform (also noted in
noodles-sam-float-format.md).

## Who writes such data

Tools storing floats in tags: minimap2 `de:f`, dorado `qs:f`/`du:f`, base-modification and methylation callers'
`B:f` arrays. Any value needing more than 6 significant digits, or outside [1e-4, 1e6), renders differently.

## Workaround in the port

The port formats records itself ([samtools-go/internal/hts/format.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/format.go) ports `sam_format1` / `sam_format_aux1`);
[samtools-go/internal/hts/cfmt.go](https://github.com/gecube/samtools-go/blob/main/internal/hts/cfmt.go) implements C's `%g` on `strconv` (with the macOS tie rule) and ports `kputd`, checked
against the oracle's libhts on 300,000 values. Marked `// findings/biogo-sam-float-format.md`.
