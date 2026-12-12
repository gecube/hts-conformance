# noodles-sam: `Programs::add` chains a new @PG differently from htslib, and panics on a dangling PP

- Crate: noodles-sam 0.95.0 (`sam::header::Programs::add`, `Programs::leaves`).
- Found by: the Rust port's @PG handling (`view -h`, `sort`, `reheader` without `--no-PG`; the contract
  compares the header text samtools writes).

## Minimal inputs

`data/pg-chains.sam`, `data/pg-two-roots.sam`, `data/pg-dangling-pp.sam` (headers only). The noodles side parses
the text into `sam::Header`, calls `programs_mut().add("samtools", map)` with PN/VN/CL, and writes the header
with `sam::io::Writer`; the htslib side is `samtools view -H` (argv[0] `samtools`).

`pg-chains.sam` (`bwa` <- `samtools`, and an unrelated `picard`):

```
samtools: @PG ID:samtools.1      PN:samtools PP:samtools VN:1.25 CL:...
noodles:  @PG ID:samtools-picard PN:samtools VN:1.25 CL:... PP:picard
          @PG ID:samtools-samtools PN:samtools VN:1.25 CL:... PP:samtools
```

`pg-two-roots.sam` (`bwa`, `gatk`, no PP):

```
samtools: @PG ID:samtools        PN:samtools PP:gatk VN:1.25 CL:...
noodles:  @PG ID:samtools        PN:samtools VN:1.25 CL:... PP:bwa
          @PG ID:samtools-gatk   PN:samtools VN:1.25 CL:... PP:gatk
```

`pg-dangling-pp.sam` (`@PG ID:samtools PN:samtools PP:gone`): samtools warns ("PP link to missing program") and
adds `ID:samtools.1 PP:samtools`; noodles parses the header, then `add` panics in `Programs::leaves`
(`programs.rs:198`, "no entry found for key": `has_cycle` indexes the map with the missing PP id).

## htslib vs noodles

htslib (`sam_hdr_link_pg`, `sam_hdr_add_pg` in header.c) adds one line per chain end that has a predecessor;
programs that neither have a PP nor are anyone's PP count only when there is no chain at all, and then only the
last one. A clashing ID gets `.1`, `.2`, ... from a per-header counter, and PP comes before the caller's tags.
noodles adds one line per leaf (every program nobody points to, isolated ones included), names all but the
first `<id>-<previous id>`, and appends PP after the other fields.

## Verdict

Two things. The chaining is a difference the spec allows: SAMv1 §1.3 requires unique @PG IDs and gives PP as the
previous program, but says nothing on how a tool appends itself. The panic is a bug: a header noodles reads
without error (a PP that names no @PG, which htslib only warns about) makes `Programs::add` abort the process.

## Who writes such data

Every samtools/bwa/GATK/Picard run appends @PG lines; files merged or concatenated from several pipelines have
several chains and isolated programs, and headers edited by hand or filtered (`samtools reheader`, `view
--remove-PG`-style tools) leave PP links to removed programs.

## Workaround in the port

[`samtools-rs/src/hrecs.rs`](https://github.com/gecube/samtools-rs/blob/main/src/hrecs.rs) ports htslib's header records (`sam_hrecs_*`), `sam_hdr_link_pg`, `sam_hdr_pg_id` and
`sam_hdr_add_pg`. Marked `// findings/noodles-sam-programs-add.md`.

## Upstream

No issue found (`search/issues?q=repo:zaeleus/noodles+is:issue+programs+add`, `PP+panic`, `previous+program`,
`add_program`, `PG+chain`).

## Checked by the lead (12 Dec 2026)

Own program over noodles 0.121 (sam 0.95) and own input `@PG ID:samtools PN:samtools PP:gone`: `programs_mut().add` panics ("no entry found for key"); samtools warns and adds `samtools.1`. Chain naming with `bwa <- samtools` plus an isolated `picard`: noodles adds `samtools-picard` and `samtools-samtools`, samtools one `samtools.1` (spec-allowed). No commits to noodles-sam/src/header on master since the 0.95 release (3 Dec); no upstream issue found.
