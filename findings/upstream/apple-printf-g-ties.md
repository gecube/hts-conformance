Feedback Assistant (https://feedbackassistant.apple.com or the Feedback Assistant app): macOS, the closest area for the C library / Developer Tools. Title and description:

Title: printf %g keeps trailing zeros when an integer value is rounded to even at an exact tie

Hello,

My name is Georg. While porting samtools (a bioinformatics tool) to Rust and Go and comparing the ports' output with the C tool byte for byte, we found that the C tool's output on macOS depends on what looks like a bug in printf's %g. Most of that work was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself, including the program below.

Summary: on macOS 27.0.1 (arm64), %g leaves trailing zeros in the result when the value is an integer, the digits beyond the precision are exactly one half, and rounding to even goes down. C17 7.21.6.1 paragraph 8 says of g: "unless the # flag is used, any trailing zeros are removed from the fractional portion of the result and the decimal-point character is removed if there is no fractional portion remaining."

Steps to reproduce:

```c
#include <stdio.h>
int main(void) {
    printf("%g\n", 5312405.0);
    printf("%g\n", 1000005.0);
    printf("%.3g\n", 1205.0);
    printf("%.2g\n", 105.0);
    printf("%.3g\n", 1215.0);
    printf("%.2g\n", 100.5);
    return 0;
}
```

clang t.c && ./a.out

Expected:
5.3124e+06
1e+06
1.2e+03
1e+02
1.22e+03
1e+02

Actual:
5.31240e+06
1.00000e+06
1.20e+03
1.0e+02
1.22e+03
1e+02

The last two lines are right: ties that round up and ties on non-integer values such as 100.5 come out correctly, as do values that are not ties. With the # flag the zeros are expected and the output is right.

Effect: programs that print doubles with %g on macOS produce text that differs from what the C standard specifies. samtools prints float tags in SAM with %g, so a tag holding 5312405 prints as XF:f:5.31240e+06.

Environment: macOS 27.0.1 on a Mac16,7 (Apple M4 Pro, 14 cores, 24 GB), Xcode 27.0, Apple clang 21.0.0.
