# Findings

One file per divergence: `noodles-<slug>.md` or `biogo-<slug>.md`, small inputs beside it in `data/`.

Each says: the library and version; the minimal input; the command or call; what htslib/samtools does (the oracle) and
what the library does; the verdict (bug, gap, or a difference the spec allows); the spec section; how real data gets
there (which tool or aligner writes such records) and how often; the workaround in the port (marked in code with
`findings/<file>`); an upstream issue if one exists.

Nothing here goes upstream without the owner's word.
