# noodles-vcf: the writer refuses INFO keys that VCF 4.3 forbids, also in VCF 4.0-4.2 files (ANNOVAR keys)

- Crate: noodles-vcf 0.98.0 (`vcf::io::Writer::write_variant_record`; `io/writer/record/info/field/key.rs`).
- Verdict: **gap** (spec-version handling). The key regex `^([A-Za-z_][0-9A-Za-z_.]*|1000G)$` is new in VCF 4.3
  (§1.6.1, INFO; listed in §7.2 "Changes between VCFv4.2 and VCFv4.3"); VCF 4.2 and earlier have no such rule. noodles
  reads these files, but its writer applies the 4.3 rule to every version and fails mid-record. htslib reads and
  writes them (with a warning, `[W::bcf_hrec_check] Invalid tag name`).
- Found by: probes/run.py, `bcftools-1.25/test/view.filter.annovar.vcf` (VCFv4.0, ANNOVAR output) and
  `bcftools-1.25/test/annotate21.vcf` (VCFv4.1, keys like `A-A`).
- Upstream: none found (`search/issues?q=repo:zaeleus/noodles+info+key`, `+annovar`, `+key+digit`,
  `+invalid+info+key`).

## Minimal input

`data/vcf-info-key-v41.vcf` (VCFv4.1; the key names are the ones ANNOVAR's `table_annovar.pl -vcfinput` writes):

```
##INFO=<ID=1000g2015aug_all,Number=1,Type=Float,Description="ANNOVAR 1000 Genomes AF">
##INFO=<ID=GERP++_RS,Number=1,Type=Float,Description="ANNOVAR GERP++">
1	10	.	G	T	.	.	1000g2015aug_all=0.05;GERP++_RS=3.66
```

## What happens

```
$ bcftools view --no-version -H data/vcf-info-key-v41.vcf
[W::bcf_hrec_check] Invalid tag name: "1000g2015aug_all"
[W::bcf_hrec_check] Invalid tag name: "GERP++_RS"
1	10	.	G	T	.	.	1000g2015aug_all=0.05;GERP++_RS=3.66
$ probe vcf data/vcf-info-key-v41.vcf            (RecordBuf and lazy alike)
1	10	.	G	T	.	.	error: write: invalid info
```

The header and the record are read without error (`record_bufs` returns Ok; the error is the writer's). The writer has
already written the first seven columns of the line when it fails, so the output ends in a partial record (the
behaviour zaeleus/noodles#268 describes for REF).

## Who writes such data

ANNOVAR (`table_annovar.pl -vcfinput`) names INFO fields after its databases: `1000g2015aug_all`, `ExAC_ALL`,
`GERP++_RS`, `SIFT_score`, ... in VCFv4.0-4.2 headers; such files are common in clinical pipelines. Other older tools
use `-` in keys. A port of `bcftools view` over the noodles writer cannot pass them through.

## Workaround in a port

Format INFO keys with the port's own writer (the key as read), or apply the 4.3 check only when
`header.file_format() >= 4.3` and report the record, not half of it.

## Checked by the lead (12 Dec 2026)

Own program, own VCFv4.1 input with `1000g2015aug_all` and `GERP++_RS`: the writer fails "invalid info" after the first seven columns, RecordBuf and lazy alike; bcftools warns and writes the line. No commits to noodles-vcf/src/io/writer on master since 3 Dec.
