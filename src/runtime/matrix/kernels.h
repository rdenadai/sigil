#ifndef SIGIL_MATRIX_KERNELS_H
#define SIGIL_MATRIX_KERNELS_H

/* The first include of a file with loops over elements. A build without --optimize compiles the runtime without
 * optimizations, and these loops would then be slower than the same loops in Sigil. A multiplication and the addition
 * after it stay two operations with their own rounding, so every processor gives the same result. */
#if defined(__clang__)
#pragma STDC FP_CONTRACT OFF
#elif defined(__GNUC__)
#pragma GCC optimize("O3", "no-strict-aliasing", "fp-contract=off")
#endif

#include "matrix.h"

#include <inttypes.h>

#endif
