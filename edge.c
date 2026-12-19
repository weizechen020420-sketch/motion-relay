/* One segmented wrist trial per process. Compile against an exported model.h. */
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <model.h>

enum { MIN_ROWS = 64, MAX_ROWS = 16384, MAX_LINE = 96, AXES = 4 };
static unsigned char samples[MAX_ROWS][3];

/* Bounded ASCII parser. An EOF after the final integer is a valid terminator. */
static int read_line(unsigned char row[3]) {
    int c, digits = 0, value = 0, fields = 0, bytes = 0;
    while (1) {
        c = getchar();
        if (c == EOF && ferror(stdin)) return -1;
        if (c == EOF && !bytes) return 0;
        if (c == '\r') {
            if (getchar() != '\n') return -1;
            c = '\n';
        }
        if (c != EOF && c != '\n' && ++bytes > MAX_LINE) return -1;
        if (c >= '0' && c <= '9') {
            if (++digits > 2 || fields >= 3) return -1;
            value = 10 * value + (c - '0');
            if (value > 63) return -1;
        } else {
            if (c != ' ' && c != '\t' && c != '\n' && c != EOF) return -1;
            if (digits) {
                row[fields++] = (unsigned char)value;
                digits = value = 0;
            }
            if (c == EOF || c == '\n') return fields == 3 ? 1 : -1;
        }
    }
}

static void block(int start, int end, double *out) {
    double sum[AXES] = {0}, sq[AXES] = {0}, delta[AXES] = {0}, prev[AXES] = {0};
    const double n = end - start;
    for (int i = start; i < end; ++i) {
        double v[AXES];
        for (int j = 0; j < 3; ++j)
            v[j] = (samples[i][j] - 31.5) / 21.0;
        v[3] = sqrt(v[0]*v[0] + v[1]*v[1] + v[2]*v[2]);
        for (int j = 0; j < AXES; ++j) {
            sum[j] += v[j];
            sq[j] += v[j] * v[j];
            if (i > start) delta[j] += fabs(v[j] - prev[j]);
            prev[j] = v[j];
        }
    }
    for (int j = 0; j < AXES; ++j) {
        double mean = sum[j] / n;
        *out++ = mean;
        *out++ = sqrt(fmax(0.0, sq[j] / n - mean * mean));
        *out++ = delta[j] / (n - 1.0);
    }
}

/* The runner-up must belong to a different class, even when several nearby
   prototypes belong to the winner. Preserve class order on equal distances. */
static int classify(int n, double *margin) {
    double x[DIM], first = DBL_MAX, second = DBL_MAX;
    int winner = 0;
    block(0, n, x);
    for (int k = 0; k < 4; ++k)
        block(n*k/4, n*(k+1)/4, x + 12*(k+1));
    for (int i = 0; i < DIM; ++i) x[i] = (x[i] - means[i]) / scales[i];
    for (int c = 0; c < N_CLASSES; ++c) {
        double best = DBL_MAX;
        for (unsigned p = offsets[c]; p < offsets[c+1]; ++p) {
            double distance = 0.0;
            for (int i = 0; i < DIM; ++i) {
                double d = x[i] - centers[p][i];
                distance += d*d;
            }
            if (distance < best) best = distance;
        }
        if (best < first) {
            second = first;
            first = best;
            winner = c;
        } else if (best < second) {
            second = best;
        }
    }
    *margin = second > 0.0 ? 1.0 - first / second : 0.0;
    return winner;
}

int main(void) {
    int n = 0, ok;
    unsigned char row[3];
    while ((ok = read_line(row)) == 1) {
        if (n == MAX_ROWS) {
            fputs("Trial exceeds 16384 rows.\n", stderr);
            return 2;
        }
        for (int j = 0; j < 3; ++j) samples[n][j] = row[j];
        ++n;
    }
    if (ok < 0 || n < MIN_ROWS) {
        fputs("Expected 64 to 16384 rows of three integers in 0..63.\n", stderr);
        return 2;
    }
    double margin;
    int winner = classify(n, &margin);
    int review = margin < threshold;
    int written = printf("{\"samples\":%d,\"winner\":%d,\"candidate\":\"%s\","
                         "\"margin\":%.17g,\"review\":%s,\"label\":\"%s\"}\n",
                         n, winner, activities[winner], margin, review ? "true" : "false",
                         review ? "review" : activities[winner]);
    return (written < 0 || fflush(stdout) != 0) ? EXIT_FAILURE : EXIT_SUCCESS;
}
