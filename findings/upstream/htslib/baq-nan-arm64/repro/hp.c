// When does probaln_glocal() give a NaN likelihood? A read identical to the reference, with a run of n T's; base
// qualities 0 over a prefix (as the overlap adjustment leaves them), 37 after. Prints, for each n, whether Pr1 is NaN.
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "htslib/hts.h"
int probaln_glocal_pr1(const uint8_t *, int, const uint8_t *, int, const uint8_t *, const probaln_par_t *, int *, uint8_t *);
extern double probaln_last_pr1;
static const char *flank = "ACGGACAGCAGGCACAGCGACAGGCAGACG";   // 30 bases, no T
int main(void) {
    probaln_par_t conf = { 0.001f, 0.1f, 7 };
    for (int mode = 0; mode < 2; mode++) {
        printf("%s:", mode ? "quality 0 on the T run only" : "quality 0 on the flank and the T run");
        for (int n = 4; n <= 40; n++) {
            uint8_t rd[300], rf[310], ql[300]; int l = 0, st[300]; uint8_t q[300];
            for (int i = 0; i < 30; i++) rd[l++] = strchr("ACGT", flank[i]) - "ACGT";
            for (int i = 0; i < n; i++) rd[l++] = 3;
            for (int i = 0; i < 60; i++) rd[l++] = strchr("ACGT", flank[29 - i % 30]) - "ACGT";
            for (int i = 0; i < l; i++) ql[i] = (i < 30 + n && (mode == 0 || i >= 30)) ? 0 : 37;
            rf[0] = 0; rf[1] = 1; rf[2] = 2; memcpy(rf + 3, rd, l); rf[l + 3] = 2; rf[l + 4] = 1; rf[l + 5] = 0;
            probaln_glocal_pr1(rf, l + 6, rd, l, ql, &conf, st, q);
            if (isnan(probaln_last_pr1)) printf(" %d", n);
        }
        printf(" (run lengths with a NaN likelihood, of 4..40)\n");
    }
    return 0;
}
