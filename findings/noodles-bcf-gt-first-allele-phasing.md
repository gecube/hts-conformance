# noodles-bcf: the RecordBuf decoder keeps the first allele's phase bit, so `.` and spec-encoded `0|1` fail to print

- Crates: noodles-bcf 0.96.0 (`bcf::io::Reader::record_bufs` / `read_record_buf`), noodles-vcf 0.98.0
  (`vcf::io::Writer::write_variant_record`).
- Verdict: **bug**. VCF 4.4 §6.3.3: "When processing VCF version 4.3 or earlier files, the phasing of the first allele
  should be treated as missing and inferred from the remaining alleles." The lazy `bcf::Record` does this; the
  RecordBuf decoder does not, and the VCF writer then refuses the genotype.
- Found by: probes/run.py (`htslib-1.25/test/tabix/vcf_file.bcf`, GT `0x06 0x81`: an unphased haploid `2` written by
  an older htslib).
- Upstream: none found (`search/issues?q=repo:zaeleus/noodles+phasing`, `+bcf+genotype`, `+haploid`,
  `+first+allele`). #453 (BCF 2.1) and #449 (GT padding) are other issues.

## Minimal input

`data/bcf-gt-v42.vcf` (VCFv4.2, three samples: `.`, `0|1`, `1`) and `data/bcf-gt-v42.bcf`, written from it by
`bcftools view -Ob` (htslib 1.25). htslib 1.25 encodes the GTs as `[0x00 0x81] [0x03 0x05] [0x05 0x81]`: it sets the
first allele's phase bit for `0|1` and for the haploid `1`, but not for the missing haploid `.`.

`data/bcf-gt-v43-encoding.bcf`: the same record with the GT bytes as VCF 4.3 §6.3.3 lists them:
`[0x00 0x81] [0x02 0x05] [0x04 0x81]` ("0|1 ... 0x02 05", "1 ... as a haploid it is represented by a single byte
0x04"). Made by patching those six bytes of the decompressed file and re-bgzipping. Older htslib wrote this
encoding: its own test file `tabix/vcf_file.bcf` has the unphased haploid `2` as `0x06 0x81`.

## What happens

```
$ bcftools view --no-version -H data/bcf-gt-v42.bcf          (same for bcf-gt-v43-encoding.bcf)
1	10	.	G	T	.	.	.	GT	.	0|1	1

$ probe bcf data/bcf-gt-v42.bcf                 # record_bufs, then write_variant_record
1	10	.	G	T	.	.	.	GT	error: write: invalid samples
$ probe bcf data/bcf-gt-v43-encoding.bcf
1	10	.	G	T	.	.	.	GT	error: write: invalid samples

$ PROBE_LAZY=1 probe bcf data/bcf-gt-v43-encoding.bcf   # records(), then write_variant_record
1	10	.	G	T	.	.	.	GT	.	0|1	1
```

Each of the three samples fails on its own in the RecordBuf path (`.` in both files, `0|1` and `1` in the 4.3-encoded
one). Note also the partial line: the writer has already written the first nine columns when it fails.

## Why

- `bcf/src/record/codec/decoder/samples/values.rs`, `parse_genotype_values`: every allele, the first included, takes
  `Phasing::Phased`/`Unphased` from its own low bit, whatever the file format.
- `bcf/src/record/samples/series/value/genotype.rs`, `first_allele_phasing`: the lazy record infers the first
  allele's phasing from the others when the file format is < 4.4 (`implicit_first_allele_phasing`), as the spec
  says.
- `vcf/src/io/writer/record/samples/sample/value/genotype.rs`, `write_alleles`: for a file format < 4.4 a first
  allele whose phasing differs from the implicit one is an error ("invalid phasing", surfaced as "invalid samples"),
  since VCF < 4.4 cannot write a phasing prefix.

So `RecordBuf` holds `[(None, Unphased)]` for `.` (implicitly phased in a haploid, by 4.4 §1.6.2) and
`[(Some(0), Unphased), (Some(1), Phased)]` for `0x02 0x05`, and no VCF ≤ 4.3 writer can print them. Code that reads the
`Genotype` itself (not printing it) sees a first-allele phasing the file did not mean.

## Who writes such data

Every BCF with a VCF ≤ 4.3 header and a missing haploid genotype `.`: htslib 1.25 itself writes `.` as `0x00 0x81`
(e.g. no-calls on chrX/chrY/MT in males, or from haploid callers). Every phased or haploid BCF written with the
VCF 4.3 encoding (older htslib, as `vcf_file.bcf` shows, and other BCF writers that follow the 4.3 table).

## Workaround in a port

Read BCF through the lazy `bcf::Record` (it infers the phasing) or, after `record_bufs`, rewrite the first allele's
phasing from the others when `header.file_format() < 4.4` before writing.

## Checked by the lead (12 Dec 2026)

Own program, own input (VCFv4.2, GT `.`, `0|1`, `1`, converted by bcftools 1.25): RecordBuf -> VCF writer fails "invalid samples" after writing the first nine columns; the lazy path and bcftools print `.  0|1  1`. The failing sample is the missing haploid `.` (bytes `00 81`). With the GT bytes patched to the VCF 4.3 encodings `02 05` (0|1) and `04 81` (1), RecordBuf fails on each, lazy and bcftools read them. No commits to noodles-bcf/src/record on master since 3 Dec.
