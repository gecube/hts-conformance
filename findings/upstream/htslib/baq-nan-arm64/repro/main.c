// Calls htslib 1.25's probaln_glocal() (probaln.c, unmodified) on one read's inputs and prints its result.
// probaln_glocal_pr1() is a copy of the same function with one added line that keeps Pr1 (see mkcopy.py).
#include <limits.h>
#include <stdio.h>
#include <stdint.h>
#include "htslib/hts.h"
#include "case.h"
int probaln_glocal_pr1(const uint8_t *, int, const uint8_t *, int, const uint8_t *, const probaln_par_t *, int *, uint8_t *);
extern double probaln_last_pr1;
#define N(a) ((int)(sizeof(a) / sizeof((a)[0])))
int main(void) {
    probaln_par_t conf = { 0.001f, 0.1f, 7 };
    int state[N(query)];
    uint8_t q[N(query)];
    int ret = probaln_glocal(ref, N(ref), query, N(query), qual, &conf, state, q);
    printf("probaln_glocal() = %d", ret);
    if (ret == INT_MIN) printf(" (INT_MIN, failure)");
    else printf(", state[0] = %d, q[0] = %d", state[0], q[0]);
    int state1[N(query)];
    uint8_t q1[N(query)];
    probaln_glocal_pr1(ref, N(ref), query, N(query), qual, &conf, state1, q1);
    printf("; Pr1 = %f\n", probaln_last_pr1);
    return 0;
}
