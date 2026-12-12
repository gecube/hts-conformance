# noodles-sam: `f` and `B:f` values are written with the shortest round-trip digits, not htslib's `%g`

- Crates: noodles-sam 0.95.0 (`sam::io::Writer`), noodles-bam 0.100.0 (records read from BAM).
- Found by: the Rust port's `samtools view` (SAM output must be byte-identical); GAPS.md counts it as the
  "sam float" normalization (19 test files).

## Minimal input

`data/sam-float-format.sam`, made BAM with `samtools view -b --no-PG`:

```
r1 0 c1 100 60 4M * 0 0 ACGT IIII Xf:f:9.9e-19 Xg:f:5312405 Xh:f:1e+20 Xb:B:f,0.1,1e-05,1234565,-0,5312405 Xd:f:0.0001
```

| field | samtools 1.25 (macOS) | noodles (`bam::io::Reader` -> `sam::io::Writer`) |
|---|---|---|
| `Xg:f` 5312405 | `5.31240e+06` | `5312405` |
| `Xh:f` 1e20 | `1e+20` | `1e20` |
| `Xb:B:f` | `0.1,1e-05,1.23456e+06,-0,5.31240e+06` | `0.1,0.00001,1234565,-0,5312405` |
| `Xf:f`, `Xd:f` | `9.9e-19`, `0.0001` | same |

## htslib vs noodles

htslib prints a single `f` with `ksprintf(ks, "f:%g", ...)` (libc `%g`, 6 significant digits) and each `B:f`
element with `kputd` (kstring.c: its own rounding for 1e-4 <= |x| <= 999999, `%g` outside). noodles writes the
shortest decimal that reads back to the same `f32` (Rust's `Display`), without an exponent sign.

The `%g` output itself depends on the C library: for an exact tie at the sixth digit (5312405 = 5.312405e6)
macOS libc (gdtoa) prints `5.31240e+06`, keeping the trailing zero that `%g` should strip; glibc prints
`5.3124e+06`. So samtools' SAM text for such values differs between platforms too.

## Verdict

Difference the spec allows. SAMv1 §1.5 gives `f` the regex `[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?` and requires
no particular rendering; noodles' is lossless where `%g` rounds to 6 digits (`1234565` -> `1.23456e+06`).

## Who writes such data

Tools storing floats in tags, e.g. minimap2 `de:f` (divergence) and ONT dorado `qs:f`/`du:f`. Any value that
needs more than 6 significant digits, or is >= 1e6 or < 1e-4, renders differently.

## Workaround in the port

[`samtools-rs/src/samfmt.rs`](https://github.com/gecube/samtools-rs/blob/main/src/samfmt.rs) ports `sam_format_aux1`; [`samtools-rs/src/numfmt.rs`](https://github.com/gecube/samtools-rs/blob/main/src/numfmt.rs) calls the platform `snprintf("%g")` for `f`/`d`
(so the port matches the oracle on its own libc, macOS quirk included) and ports `kputd` for `B:f`. Marked
`// findings/noodles-sam-float-format.md`.

## Upstream

No issue found (`search/issues?q=repo:zaeleus/noodles+is:issue+float+sam`, `float+htslib`).
