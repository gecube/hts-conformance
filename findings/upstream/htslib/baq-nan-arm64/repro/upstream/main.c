#include <stdio.h>
#include <stdint.h>
#include "htslib/hts.h"
#include "case.h"   /* ref[], query[], qual[]: one read's inputs as sam_prob_realn() passes them */
#define N(a) ((int)(sizeof(a) / sizeof((a)[0])))
int main(void) {
    probaln_par_t conf = { 0.001f, 0.1f, 7 };   /* as sam_prob_realn() sets them for this read */
    int state[N(query)]; uint8_t q[N(query)];
    printf("probaln_glocal() = %d\n", probaln_glocal(ref, N(ref), query, N(query), qual, &conf, state, q));
    return 0;
}
