# hts-ports

Experimental ports of samtools (then bcftools, minibwa) to Rust (over noodles) and Go (over biogo/hts), held to the C
tools' interface by a differential harness. The ports are also a way to find bugs and gaps in noodles and biogo/hts.

| Path | What |
|---|---|
| `spec/commands.tsv` | The contract: each command the harness runs, on which inputs, and how it is compared. Flags come from GenACGT's calls. |
| `oracle/build.sh` | Builds the reference C tools: htslib, samtools, bcftools 1.25 with libdeflate 1.27 (SHA-256 checked). |
| `corpus/gen.sh` | Builds the corpus: upstream htslib/samtools test files as BAM (as given and sorted + indexed), synthetic BAMs (`synth.py`), damaged files. |
| `harness/diff.py` | Runs each case on the oracle and on the ports and compares; `--bench` times them on the 1M-read BAM. |
| `rs/` | Rust port (binary `target/release/samtools`). |
| `go/` | Go port (binary `go/bin/samtools`). |
| `probes/` | Small readers over noodles and biogo/hts, to map what each library reads correctly. |
| `findings/` | One file per divergence of noodles or biogo/hts from htslib: minimal input, expected, actual, verdict. |
| `KNOWN_DISCREPANCIES.md` | The divergences we did not file upstream (spec-allowed, already known, or the platform), and how the ports handle each. |

```sh
oracle/build.sh && corpus/gen.sh
python3 -I harness/diff.py --impl rs,go            # all cases
python3 -I harness/diff.py --impl go --case view_h --file synth
python3 -I harness/diff.py --bench
```
