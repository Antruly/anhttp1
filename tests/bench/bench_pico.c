/* picohttpparser benchmark, same bundle input and iteration counts as
 * bench_anhttp1.anl and bench_verilith.rs. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "picohttpparser.h"

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static uint32_t rd32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static volatile uint64_t sink;

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 2;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *data = (unsigned char *)malloc((size_t)sz);
    if (fread(data, 1, (size_t)sz, f) != (size_t)sz) return 2;
    fclose(f);
    size_t pos = 0;
    uint32_t count = rd32(data + pos); pos += 4;
    struct phr_header *headers = (struct phr_header *)malloc(sizeof(*headers) * 100);
    unsigned char *work = (unsigned char *)malloc(1 << 20);
    for (uint32_t idx = 0; idx < count; idx++) {
        uint8_t kind = data[pos++];
        uint32_t len = rd32(data + pos); pos += 4;
        const char *buf = (const char *)(data + pos);
        pos += len;
        uint64_t iters = kind == 2 ? 20000 : (len < 100 ? 200000 : 100000);
        uint64_t chk = 0, rounds = 2000;
        if (kind == 0) {
            for (uint64_t i = 0; i < rounds; i++) {
                const char *m, *p; size_t ml, pl; int minor; size_t n = 100;
                int r = phr_parse_request(buf, len, &m, &ml, &p, &pl, &minor, headers, &n, 0);
                chk ^= (uint64_t)r + n + (uint64_t)minor;
            }
            uint64_t t0 = now_ns();
            for (uint64_t i = 0; i < iters; i++) {
                const char *m, *p; size_t ml, pl; int minor; size_t n = 100;
                int r = phr_parse_request(buf, len, &m, &ml, &p, &pl, &minor, headers, &n, 0);
                chk ^= (uint64_t)r + n + (uint64_t)minor;
            }
            uint64_t t1 = now_ns();
            printf("entry %u iters %llu ns %llu\n", idx, (unsigned long long)iters, (unsigned long long)(t1 - t0));
        } else if (kind == 1) {
            for (uint64_t i = 0; i < rounds; i++) {
                int minor, status; const char *msg; size_t ml; size_t n = 100;
                int r = phr_parse_response(buf, len, &minor, &status, &msg, &ml, headers, &n, 0);
                chk ^= (uint64_t)r + n + (uint64_t)status;
            }
            uint64_t t0 = now_ns();
            for (uint64_t i = 0; i < iters; i++) {
                int minor, status; const char *msg; size_t ml; size_t n = 100;
                int r = phr_parse_response(buf, len, &minor, &status, &msg, &ml, headers, &n, 0);
                chk ^= (uint64_t)r + n + (uint64_t)status;
            }
            uint64_t t1 = now_ns();
            printf("entry %u iters %llu ns %llu\n", idx, (unsigned long long)iters, (unsigned long long)(t1 - t0));
        } else {
            for (uint64_t i = 0; i < rounds; i++) {
                memcpy(work, buf, len);
                size_t n = len;
                struct phr_chunked_decoder d;
                memset(&d, 0, sizeof d);
                int r = (int)phr_decode_chunked(&d, (char *)work, &n);
                chk ^= (uint64_t)r + n;
            }
            uint64_t t0 = now_ns();
            for (uint64_t i = 0; i < iters; i++) {
                memcpy(work, buf, len);
                size_t n = len;
                struct phr_chunked_decoder d;
                memset(&d, 0, sizeof d);
                int r = (int)phr_decode_chunked(&d, (char *)work, &n);
                chk ^= (uint64_t)r + n;
            }
            uint64_t t1 = now_ns();
            printf("entry %u iters %llu ns %llu\n", idx, (unsigned long long)iters, (unsigned long long)(t1 - t0));
        }
        sink ^= chk;
    }
    free(work);
    free(headers);
    free(data);
    return 0;
}
