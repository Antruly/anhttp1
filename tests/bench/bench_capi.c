/* C ABI microbenchmark: anhttp1 C ABI vs llhttp 9.5.0 strict mode.
 *
 * Consumes the same messages.bin bundle as the five-column benchmark and
 * measures head parsing of request/response entries:
 *   - anhttp1: anhttp1_parse_request/response + scalar accessors + free
 *     (the C ABI copies the input internally, allocates the header table and
 *     result carrier, then releases them);
 *   - anhttp1_parser: reusable parser context (anhttp1_parser_new once,
 *     then anhttp1_parser_parse_request/response + scalar accessors per
 *     iteration; the input is copied into the context's reusable buffer);
 *   - anhttp1_parser_info: same reusable context but the parse call also
 *     fills anhttp1_result_info (one C call per parse, no accessor calls);
 *   - llhttp: llhttp_init + llhttp_execute stopping at headers complete;
 *   - llhttp_copy: memcpy of the message into a work buffer followed by the
 *     same llhttp parse, so both sides pay an input copy.
 *
 * This is a C ABI microbenchmark, not an HttpArena end-to-end measurement.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "anhttp1.h"
#include "llhttp.h"

static uint32_t rd32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

typedef struct {
    uint64_t hash;
    int in_field;
    int headers;
    int complete;
    int status;
} cb_ctx;

static int cb_begin(llhttp_t *p) {
    (void)p;
    return 0;
}

static int cb_method(llhttp_t *p, const char *at, size_t n) {
    cb_ctx *c = (cb_ctx *)p->data;
    (void)at;
    c->hash = (c->hash ^ (uint64_t)n) * 1099511628211ULL;
    return 0;
}

static int cb_url(llhttp_t *p, const char *at, size_t n) {
    cb_ctx *c = (cb_ctx *)p->data;
    (void)at;
    c->hash = (c->hash ^ ((uint64_t)n + 1)) * 1099511628211ULL;
    return 0;
}

static int cb_status(llhttp_t *p, const char *at, size_t n) {
    cb_ctx *c = (cb_ctx *)p->data;
    (void)at;
    c->hash = (c->hash ^ ((uint64_t)n + 2)) * 1099511628211ULL;
    return 0;
}

static int cb_header_field(llhttp_t *p, const char *at, size_t n) {
    cb_ctx *c = (cb_ctx *)p->data;
    (void)at;
    if (!c->in_field) {
        c->in_field = 1;
        c->headers++;
    }
    c->hash = (c->hash ^ (uint64_t)n) * 1099511628211ULL;
    return 0;
}

static int cb_header_value(llhttp_t *p, const char *at, size_t n) {
    cb_ctx *c = (cb_ctx *)p->data;
    (void)at;
    c->in_field = 0;
    c->hash = (c->hash ^ ((uint64_t)n + 3)) * 1099511628211ULL;
    return 0;
}

static int cb_headers_complete(llhttp_t *p) {
    cb_ctx *c = (cb_ctx *)p->data;
    c->complete = 1;
    c->status = p->status_code;
    /* Stop at the head: anhttp1 parse_request/response is head-only. */
    return HPE_PAUSED;
}

static int cb_body(llhttp_t *p, const char *at, size_t n) {
    (void)p;
    (void)at;
    (void)n;
    return 0;
}

static llhttp_settings_t g_settings;
static volatile uint64_t g_sink;

static void init_settings(void) {
    llhttp_settings_init(&g_settings);
    g_settings.on_message_begin = cb_begin;
    g_settings.on_method = cb_method;
    g_settings.on_url = cb_url;
    g_settings.on_status = cb_status;
    g_settings.on_header_field = cb_header_field;
    g_settings.on_header_value = cb_header_value;
    g_settings.on_headers_complete = cb_headers_complete;
    g_settings.on_body = cb_body;
}

__attribute__((noinline))
static void prime_anhttp1(const unsigned char *data, size_t len, int kind) {
    uint64_t h = kind == 0
                     ? (uint64_t)anhttp1_parse_request(data, len, 100)
                     : (uint64_t)anhttp1_parse_response(data, len, 100, false,
                                                        false);
    if (h > 0) {
        g_sink ^= anhttp1_result_head_len((int64_t)h);
        anhttp1_result_free((int64_t)h);
    }
}

__attribute__((noinline))
static void prime_anhttp1_parser_info(anhttp1_parser p,
                                      const unsigned char *data, size_t len,
                                      int kind) {
    anhttp1_result_info info;
    int64_t rc = kind == 0
                     ? anhttp1_parser_parse_request_info(p, data, len, 100, &info)
                     : anhttp1_parser_parse_response_info(p, data, len, 100,
                                                          false, false, &info);
    if (rc == 0) {
        g_sink ^= info.head_len;
    }
}

__attribute__((noinline))
static uint64_t run_anhttp1_parser_info_once(anhttp1_parser p,
                                             const unsigned char *data,
                                             size_t len, int kind) {
    anhttp1_result_info info;
    int64_t rc = kind == 0
                     ? anhttp1_parser_parse_request_info(p, data, len, 100, &info)
                     : anhttp1_parser_parse_response_info(p, data, len, 100,
                                                          false, false, &info);
    uint64_t chk = (uint64_t)rc;
    if (rc == 0) {
        chk ^= (uint64_t)info.status;
        chk ^= (uint64_t)info.err << 2;
        chk ^= info.head_len << 3;
        chk ^= info.body_kind << 5;
        chk ^= info.header_count << 7;
        chk ^= info.method_len << 11;
        chk ^= info.target_len << 13;
        chk ^= info.reason_len << 17;
    }
    return chk;
}

__attribute__((noinline))
static void prime_llhttp(const unsigned char *data, size_t len, int kind,
                         unsigned char *work, int do_copy) {
    if (do_copy) memcpy(work, data, len);
    const unsigned char *src = do_copy ? work : data;
    cb_ctx ctx;
    memset(&ctx, 0, sizeof(ctx));
    llhttp_t p;
    llhttp_init(&p, kind == 0 ? HTTP_REQUEST : HTTP_RESPONSE, &g_settings);
    p.data = &ctx;
    g_sink ^= (uint64_t)llhttp_execute(&p, (const char *)src, len);
}

__attribute__((noinline))
static uint64_t run_anhttp1_once(const unsigned char *data, size_t len, int kind) {
    uint64_t h = kind == 0
                     ? (uint64_t)anhttp1_parse_request(data, len, 100)
                     : (uint64_t)anhttp1_parse_response(data, len, 100, false,
                                                        false);
    uint64_t chk = 0;
    if (h > 0) {
        chk ^= (uint64_t)anhttp1_result_status((int64_t)h);
        chk ^= (uint64_t)anhttp1_result_err((int64_t)h) << 2;
        chk ^= anhttp1_result_head_len((int64_t)h) << 3;
        chk ^= anhttp1_result_body_kind((int64_t)h) << 5;
        chk ^= anhttp1_result_header_count((int64_t)h) << 7;
        chk ^= anhttp1_result_method_len((int64_t)h) << 11;
        chk ^= anhttp1_result_target_len((int64_t)h) << 13;
        chk ^= anhttp1_result_reason_len((int64_t)h) << 17;
        anhttp1_result_free((int64_t)h);
    }
    return chk;
}

__attribute__((noinline))
static void prime_anhttp1_parser(anhttp1_parser p, const unsigned char *data,
                                 size_t len, int kind) {
    int64_t rc = kind == 0
                     ? anhttp1_parser_parse_request(p, data, len, 100)
                     : anhttp1_parser_parse_response(p, data, len, 100, false,
                                                     false);
    if (rc == 0) {
        g_sink ^= anhttp1_parser_head_len(p);
    }
}

__attribute__((noinline))
static uint64_t run_anhttp1_parser_once(anhttp1_parser p,
                                        const unsigned char *data, size_t len,
                                        int kind) {
    int64_t rc = kind == 0
                     ? anhttp1_parser_parse_request(p, data, len, 100)
                     : anhttp1_parser_parse_response(p, data, len, 100, false,
                                                     false);
    uint64_t chk = (uint64_t)rc;
    if (rc == 0) {
        chk ^= (uint64_t)anhttp1_parser_status(p);
        chk ^= (uint64_t)anhttp1_parser_err(p) << 2;
        chk ^= anhttp1_parser_head_len(p) << 3;
        chk ^= anhttp1_parser_body_kind(p) << 5;
        chk ^= anhttp1_parser_header_count(p) << 7;
        chk ^= anhttp1_parser_method_len(p) << 11;
        chk ^= anhttp1_parser_target_len(p) << 13;
        chk ^= anhttp1_parser_reason_len(p) << 17;
    }
    return chk;
}

__attribute__((noinline))
static uint64_t run_llhttp_once(const unsigned char *data, size_t len, int kind,
                                unsigned char *work, int do_copy) {
    if (do_copy) memcpy(work, data, len);
    const unsigned char *src = do_copy ? work : data;
    cb_ctx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.hash = 14695981039346656037ULL;
    llhttp_t p;
    llhttp_init(&p, kind == 0 ? HTTP_REQUEST : HTTP_RESPONSE, &g_settings);
    p.data = &ctx;
    llhttp_errno_t e = llhttp_execute(&p, (const char *)src, len);
    uint64_t chk = (uint64_t)e;
    chk ^= (uint64_t)ctx.complete << 8;
    chk ^= (uint64_t)ctx.headers << 12;
    chk ^= (uint64_t)ctx.status << 20;
    chk ^= ctx.hash << 24;
    return chk;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s messages.bin [--only idx] [--mode M] "
                        "[--iters N] [--warmup N]\n", argv[0]);
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 2;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *raw = (unsigned char *)malloc((size_t)sz);
    if (!raw || fread(raw, 1, (size_t)sz, f) != (size_t)sz) return 2;
    fclose(f);

    int only = -1;
    const char *mode = "all";
    long iters = -1;
    long warmup = -1;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--only") && i + 1 < argc) only = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--mode") && i + 1 < argc) mode = argv[++i];
        else if (!strcmp(argv[i], "--iters") && i + 1 < argc) iters = atol(argv[++i]);
        else if (!strcmp(argv[i], "--warmup") && i + 1 < argc) warmup = atol(argv[++i]);
    }

    init_settings();
    size_t pos = 0;
    uint32_t count = rd32(raw + pos);
    pos += 4;
    unsigned char *work = (unsigned char *)malloc(1 << 20);
    if (!work) return 2;
    for (uint32_t idx = 0; idx < count; idx++) {
        uint8_t kind = raw[pos++];
        uint32_t len = rd32(raw + pos);
        pos += 4;
        const unsigned char *payload = raw + pos;
        pos += len;
        if (kind == 2) continue; /* chunked body entry: not a head message */
        if (only >= 0 && (uint32_t)only != idx) continue;
        uint64_t n = iters > 0 ? (uint64_t)iters
                               : (len < 100 ? 50000ULL : 20000ULL);
        uint64_t w = warmup >= 0 ? (uint64_t)warmup : 1000ULL;
        prime_anhttp1(payload, len, kind);
        prime_llhttp(payload, len, kind, work, 0);
        prime_llhttp(payload, len, kind, work, 1);
        const char *names[5] = {"anhttp1", "anhttp1_parser",
                            "anhttp1_parser_info", "llhttp", "llhttp_copy"};
        for (int m = 0; m < 5; m++) {
            if (strcmp(mode, "all") && strcmp(mode, names[m])) continue;
            uint64_t chk = 0;
            if (m == 0) {
                for (uint64_t i = 0; i < w; i++)
                    chk ^= run_anhttp1_once(payload, len, kind);
                struct timespec t0, t1;
                clock_gettime(CLOCK_MONOTONIC, &t0);
                for (uint64_t i = 0; i < n; i++)
                    chk ^= run_anhttp1_once(payload, len, kind);
                clock_gettime(CLOCK_MONOTONIC, &t1);
                uint64_t ns = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                              (uint64_t)(t1.tv_nsec - t0.tv_nsec);
                g_sink ^= chk;
                printf("entry %u tool %s iters %llu ns %llu len %u kind %u\n",
                       idx, names[m], (unsigned long long)n,
                       (unsigned long long)ns, len, kind);
            } else if (m == 1 || m == 2) {
                anhttp1_parser p = anhttp1_parser_new();
                if (p <= 0) return 2;
                if (m == 1) {
                    prime_anhttp1_parser(p, payload, len, kind);
                    for (uint64_t i = 0; i < w; i++)
                        chk ^= run_anhttp1_parser_once(p, payload, len, kind);
                    struct timespec t0, t1;
                    clock_gettime(CLOCK_MONOTONIC, &t0);
                    for (uint64_t i = 0; i < n; i++)
                        chk ^= run_anhttp1_parser_once(p, payload, len, kind);
                    clock_gettime(CLOCK_MONOTONIC, &t1);
                    uint64_t ns = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                                  (uint64_t)(t1.tv_nsec - t0.tv_nsec);
                    anhttp1_parser_free(p);
                    g_sink ^= chk;
                    printf("entry %u tool %s iters %llu ns %llu len %u kind %u\n",
                           idx, names[m], (unsigned long long)n,
                           (unsigned long long)ns, len, kind);
                } else {
                    prime_anhttp1_parser_info(p, payload, len, kind);
                    for (uint64_t i = 0; i < w; i++)
                        chk ^= run_anhttp1_parser_info_once(p, payload, len, kind);
                    struct timespec t0, t1;
                    clock_gettime(CLOCK_MONOTONIC, &t0);
                    for (uint64_t i = 0; i < n; i++)
                        chk ^= run_anhttp1_parser_info_once(p, payload, len, kind);
                    clock_gettime(CLOCK_MONOTONIC, &t1);
                    uint64_t ns = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                                  (uint64_t)(t1.tv_nsec - t0.tv_nsec);
                    anhttp1_parser_free(p);
                    g_sink ^= chk;
                    printf("entry %u tool %s iters %llu ns %llu len %u kind %u\n",
                           idx, names[m], (unsigned long long)n,
                           (unsigned long long)ns, len, kind);
                }
            } else {
                int do_copy = (m == 4);
                for (uint64_t i = 0; i < w; i++)
                    chk ^= run_llhttp_once(payload, len, kind, work, do_copy);
                struct timespec t0, t1;
                clock_gettime(CLOCK_MONOTONIC, &t0);
                for (uint64_t i = 0; i < n; i++)
                    chk ^= run_llhttp_once(payload, len, kind, work, do_copy);
                clock_gettime(CLOCK_MONOTONIC, &t1);
                uint64_t ns = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                              (uint64_t)(t1.tv_nsec - t0.tv_nsec);
                g_sink ^= chk;
                printf("entry %u tool %s iters %llu ns %llu len %u kind %u\n",
                       idx, names[m], (unsigned long long)n,
                       (unsigned long long)ns, len, kind);
            }
        }
    }
    free(work);
    free(raw);
    return 0;
}
