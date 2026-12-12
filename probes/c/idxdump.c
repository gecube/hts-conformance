// idxdump: prints what htslib reads from a BAI, CSI or TBI index, in the canonical form the probes print.
//   idxdump <index-file>
// Output:
//   fmt <bai|csi|tbi>
//   conf <preset> <sc> <bc> <ec> <meta> <skip>   (tabix configuration, TBI or CSI with tabix meta only)
//   name <i> <name>                              (TBI or CSI with tabix meta only)
//   refs <n>
//   stat <i> <mapped> <unmapped>                 (or "-" "-" without a metadata pseudo-bin)
//   no_coor <n>
//   chunks <i> <beg>-<end>,...                   (virtual offsets of a whole-reference query)
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <htslib/hts.h>
#include <htslib/tbx.h>

int main(int argc, char **argv) {
    if (argc != 2) { fprintf(stderr, "usage: idxdump <index>\n"); return 2; }
    const char *fn = argv[1];
    hts_idx_t *idx = hts_idx_load3(fn, fn, 0, HTS_IDX_SILENT_FAIL);
    if (!idx) { fprintf(stderr, "error: could not load index %s\n", fn); return 1; }
    int fmt = hts_idx_fmt(idx);
    printf("fmt\t%s\n", fmt == HTS_FMT_BAI ? "bai" : fmt == HTS_FMT_CSI ? "csi" : fmt == HTS_FMT_TBI ? "tbi" : "?");
    uint32_t l_meta = 0;
    uint8_t *meta = hts_idx_get_meta(idx, &l_meta);
    if (fmt == HTS_FMT_TBI || (fmt == HTS_FMT_CSI && meta && l_meta >= 28)) {
        tbx_t *tbx = tbx_index_load3(fn, fn, HTS_IDX_SILENT_FAIL);
        if (!tbx) { fprintf(stderr, "error: could not load tabix meta %s\n", fn); return 1; }
        printf("conf\t%d\t%d\t%d\t%d\t%d\t%d\n", tbx->conf.preset, tbx->conf.sc, tbx->conf.bc, tbx->conf.ec,
               tbx->conf.meta_char, tbx->conf.line_skip);
        int n = 0;
        const char **names = tbx_seqnames(tbx, &n);
        for (int i = 0; i < n; i++) printf("name\t%d\t%s\n", i, names[i]);
        free(names);
        tbx_destroy(tbx);
    }
    int nseq = hts_idx_nseq(idx);
    printf("refs\t%d\n", nseq);
    for (int i = 0; i < nseq; i++) {
        uint64_t mapped = 0, unmapped = 0;
        if (hts_idx_get_stat(idx, i, &mapped, &unmapped) == 0)
            printf("stat\t%d\t%llu\t%llu\n", i, (unsigned long long)mapped, (unsigned long long)unmapped);
        else
            printf("stat\t%d\t-\t-\n", i);
    }
    printf("no_coor\t%llu\n", (unsigned long long)hts_idx_get_n_no_coor(idx));
    for (int i = 0; i < nseq; i++) {
        hts_itr_t *itr = hts_itr_query(idx, i, 0, HTS_POS_MAX, NULL);
        printf("chunks\t%d\t", i);
        if (!itr) { printf("error\n"); continue; }
        for (int j = 0; j < itr->n_off; j++)
            printf("%s%llu-%llu", j ? "," : "", (unsigned long long)itr->off[j].u, (unsigned long long)itr->off[j].v);
        printf("\n");
        hts_itr_destroy(itr);
    }
    hts_idx_destroy(idx);
    return 0;
}
