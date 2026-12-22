/* Full-message streaming benchmark: anhttp1 streaming C ABI vs llhttp 9.5.0.
 *
 * Consumes tests/bench/stream_messages.bin (same harness style as
 * bench_capi.c: fixed iteration counts, monotonic timing, alternating driver).
 * Both sides process the identical message bytes with the same feed slicing
 * (entry chunk_size), and both wire all llhttp callbacks / drain all anhttp1
 * poll events with an equivalent checksum mix.  This is a library-level
 * message-parser benchmark, not an HttpArena end-to-end result.
 */
#define _POSIX_C_SOURCE 200809L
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

static volatile uint64_t g_sink;
#define FNV_OFFSET 14695981039346656037ULL
#define FNV_PRIME 1099511628211ULL

typedef struct {
    uint64_t hash;
    int events;
} sctx;

static inline void mix_val(sctx *c, uint64_t v) {
    c->hash = (c->hash ^ v) * FNV_PRIME;
    c->events++;
}

static inline int mix_data(llhttp_t *p, const char *at, size_t n, uint64_t typ) {
    sctx *c = (sctx *)p->data;
    uint64_t v = typ ^ ((uint64_t)n * 0x9E3779B1ULL) ^
                 ((uint64_t)(unsigned char)(n ? at[0] : 0) << 32);
    mix_val(c, v);
    return 0;
}

static inline int mix_ev(llhttp_t *p, uint64_t typ) {
    sctx *c = (sctx *)p->data;
    mix_val(c, typ ^ 0x517CC1B7ULL);
    return 0;
}

/* llhttp callback type constants are arbitrary but distinct. */
static int cb_begin(llhttp_t *p) { return mix_ev(p, 1); }
static int cb_url(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 2); }
static int cb_method(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 3); }
static int cb_protocol(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 4); }
static int cb_version(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 5); }
static int cb_status(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 6); }
static int cb_field(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 7); }
static int cb_value(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 8); }
static int cb_body(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 9); }
static int cb_ext_name(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 10); }
static int cb_ext_val(llhttp_t *p, const char *a, size_t n) { return mix_data(p, a, n, 11); }
static int cb_field_done(llhttp_t *p) { return mix_ev(p, 12); }
static int cb_value_done(llhttp_t *p) { return mix_ev(p, 13); }
static int cb_url_done(llhttp_t *p) { return mix_ev(p, 14); }
static int cb_status_done(llhttp_t *p) { return mix_ev(p, 15); }
static int cb_method_done(llhttp_t *p) { return mix_ev(p, 16); }
static int cb_version_done(llhttp_t *p) { return mix_ev(p, 17); }
static int cb_protocol_done(llhttp_t *p) { return mix_ev(p, 18); }
static int cb_ext_name_done(llhttp_t *p) { return mix_ev(p, 19); }
static int cb_ext_val_done(llhttp_t *p) { return mix_ev(p, 20); }
static int cb_chunk_header(llhttp_t *p) {
    sctx *c = (sctx *)p->data;
    mix_val(c, 21 ^ ((uint64_t)p->content_length * 3));
    return 0;
}
static int cb_chunk_complete(llhttp_t *p) { return mix_ev(p, 22); }
static int cb_headers_complete(llhttp_t *p) {
    sctx *c = (sctx *)p->data;
    uint64_t v = 23 ^ ((uint64_t)p->flags << 1) ^
                 ((uint64_t)p->status_code << 9) ^
                 ((uint64_t)p->method << 25) ^
                 ((uint64_t)p->content_length << 33) ^
                 ((uint64_t)p->http_major << 57) ^
                 ((uint64_t)p->http_minor << 61);
    mix_val(c, v);
    return 0;
}
static int cb_message_complete(llhttp_t *p) {
    sctx *c = (sctx *)p->data;
    mix_val(c, 24 ^ ((uint64_t)p->flags << 4));
    return 0;
}

static llhttp_settings_t g_st;

static void init_settings(void) {
    llhttp_settings_init(&g_st);
    g_st.on_message_begin = cb_begin;
    g_st.on_url = cb_url;
    g_st.on_method = cb_method;
    g_st.on_protocol = cb_protocol;
    g_st.on_version = cb_version;
    g_st.on_status = cb_status;
    g_st.on_header_field = cb_field;
    g_st.on_header_value = cb_value;
    g_st.on_body = cb_body;
    g_st.on_chunk_extension_name = cb_ext_name;
    g_st.on_chunk_extension_value = cb_ext_val;
    g_st.on_header_field_complete = cb_field_done;
    g_st.on_header_value_complete = cb_value_done;
    g_st.on_url_complete = cb_url_done;
    g_st.on_status_complete = cb_status_done;
    g_st.on_method_complete = cb_method_done;
    g_st.on_version_complete = cb_version_done;
    g_st.on_protocol_complete = cb_protocol_done;
    g_st.on_chunk_extension_name_complete = cb_ext_name_done;
    g_st.on_chunk_extension_value_complete = cb_ext_val_done;
    g_st.on_chunk_header = cb_chunk_header;
    g_st.on_chunk_complete = cb_chunk_complete;
    g_st.on_headers_complete = cb_headers_complete;
    g_st.on_message_complete = cb_message_complete;
}

static inline void mix_event(uint64_t *hash, const anhttp1_event *ev) {
    uint64_t v = ev->type ^ ((uint64_t)ev->flags << 8) ^
                 ((uint64_t)ev->method << 16) ^
                 ((uint64_t)ev->len * 0x9E3779B1ULL) ^
                 ev->aux ^ ev->aux2;
    if (ev->data && ev->len) v ^= ((uint64_t)ev->data[0] << 32);
    *hash = (*hash ^ v) * FNV_PRIME;
}

static void drain_events(anhttp1_stream sp, uint64_t *hash, int batch) {
    if (batch) {
        const anhttp1_event *evs = NULL;
        size_t n = 0;
        if (anhttp1_stream_event_buffer(sp, &evs, &n) != 0) return;
        for (size_t i = 0; i < n; i++) mix_event(hash, &evs[i]);
        return;
    }
    anhttp1_event ev;
    while (anhttp1_stream_event_next(sp, &ev) == 1) mix_event(hash, &ev);
}

__attribute__((noinline))
static uint64_t run_anhttp1_stream(anhttp1_stream sp, const unsigned char *data,
                                   size_t len, uint32_t tag, uint32_t mask,
                                   uint32_t chunk, int batch) {
    anhttp1_stream_reset(sp);
    anhttp1_stream_set_lenient_mask(sp, mask);
    uint64_t hash = FNV_OFFSET;
    int64_t rc = 0;
    size_t off = 0;
    while (off < len) {
        size_t n = len - off;
        if (chunk && n > chunk) n = chunk;
        size_t consumed = 0;
        rc = anhttp1_stream_feed(sp, data + off, n, &consumed);
        drain_events(sp, &hash, batch);
        if (rc != 0) break;
        off += n;
    }
    int64_t fr = anhttp1_stream_finish(sp);
    drain_events(sp, &hash, batch);
    uint64_t v = (uint64_t)rc ^ ((uint64_t)fr << 8) ^
                 ((uint64_t)anhttp1_stream_errno(sp) << 16) ^
                 (anhttp1_stream_flags(sp) << 24) ^
                 ((uint64_t)anhttp1_stream_http_status(sp) << 40) ^
                 ((uint64_t)anhttp1_stream_method(sp) << 56);
    hash = (hash ^ v) * FNV_PRIME;
    (void)tag;
    return hash;
}

__attribute__((noinline))
static uint64_t run_anhttp1_stream_direct(anhttp1_stream sp,
                                          const unsigned char *data, size_t len,
                                          uint32_t tag, uint32_t mask,
                                          uint32_t chunk) {
    anhttp1_stream_reset(sp);
    anhttp1_stream_set_lenient_mask(sp, mask);
    uint64_t hash = FNV_OFFSET;
    int64_t rc = 0;
    size_t off = 0;
    while (off < len) {
        size_t n = len - off;
        if (chunk && n > chunk) n = chunk;
        size_t consumed = 0;
        const anhttp1_event *evs = NULL;
        size_t ne = 0;
        rc = anhttp1_stream_feed_direct(sp, data + off, n, &consumed,
                                        &evs, &ne);
        for (size_t i = 0; i < ne; i++) mix_event(&hash, &evs[i]);
        if (rc != 0) break;
        off += n;
    }
    const anhttp1_event *evs = NULL;
    size_t ne = 0;
    int64_t fr = anhttp1_stream_finish_direct(sp, &evs, &ne);
    for (size_t i = 0; i < ne; i++) mix_event(&hash, &evs[i]);
    uint64_t v = (uint64_t)rc ^ ((uint64_t)fr << 8) ^
                 ((uint64_t)anhttp1_stream_errno(sp) << 16) ^
                 (anhttp1_stream_flags(sp) << 24) ^
                 ((uint64_t)anhttp1_stream_http_status(sp) << 40) ^
                 ((uint64_t)anhttp1_stream_method(sp) << 56);
    hash = (hash ^ v) * FNV_PRIME;
    (void)tag;
    return hash;
}

__attribute__((noinline))
static uint64_t run_llhttp_stream(const unsigned char *data, size_t len,
                                  uint32_t tag, uint32_t mask, uint32_t chunk) {
    sctx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.hash = FNV_OFFSET;
    llhttp_t p;
    llhttp_init(&p, tag == 0 ? HTTP_REQUEST : HTTP_RESPONSE, &g_st);
    p.data = &ctx;
    p.lenient_flags = (uint16_t)mask;
    llhttp_errno_t e = HPE_OK;
    size_t off = 0;
    while (off < len) {
        size_t n = len - off;
        if (chunk && n > chunk) n = chunk;
        e = llhttp_execute(&p, (const char *)(data + off), n);
        if (e != HPE_OK) break;
        off += n;
    }
    llhttp_errno_t fe = llhttp_finish(&p);
    uint64_t v = (uint64_t)e ^ ((uint64_t)fe << 8) ^
                 ((uint64_t)p.flags << 16) ^
                 ((uint64_t)p.status_code << 24) ^
                 ((uint64_t)p.method << 40) ^
                 ((uint64_t)ctx.events << 48);
    return (ctx.hash ^ v) * FNV_PRIME;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s stream_messages.bin [--only idx] [--mode M] "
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
    size_t pos = 4;
    uint32_t count = rd32(raw);
    for (uint32_t idx = 0; idx < count; idx++) {
        if (pos + 16 > (size_t)sz) break;
        uint32_t tag = rd32(raw + pos); pos += 4;
        uint32_t mask = rd32(raw + pos); pos += 4;
        uint32_t chunk = rd32(raw + pos); pos += 4;
        uint32_t len = rd32(raw + pos); pos += 4;
        if (pos + len > (size_t)sz) break;
        const unsigned char *payload = raw + pos;
        pos += len;
        if (only >= 0 && (uint32_t)only != idx) continue;
        uint64_t n;
        uint64_t w;
        if (iters > 0) {
            n = (uint64_t)iters;
            w = warmup >= 0 ? (uint64_t)warmup : 2;
        } else if (len > 500000) {
            n = 12;
            w = 2;
        } else if (len < 100) {
            n = 100000;
            w = 1000;
        } else if (len < 10000) {
            n = 30000;
            w = 500;
        } else {
            n = 5000;
            w = 200;
        }
        int do_next = !strcmp(mode, "all") ||
                      !strcmp(mode, "anhttp1_stream_next");
        int do_an = !strcmp(mode, "all") || !strcmp(mode, "anhttp1_stream");
        int do_direct = !strcmp(mode, "anhttp1_stream_direct");
        int do_ll = !strcmp(mode, "all") || !strcmp(mode, "llhttp_stream");
        if (do_an || do_next || do_direct) {
            const char *tname = do_direct ? "anhttp1_stream_direct" :
                                (do_an ? "anhttp1_stream" : "anhttp1_stream_next");
            int batch = do_an ? 1 : 0;
            anhttp1_stream sp = do_direct
                ? anhttp1_stream_new_direct(tag == 0 ? 1 : 2)
                : anhttp1_stream_new(tag == 0 ? 1 : 2);
            if (!sp) return 2;
            uint64_t chk = 0;
            for (uint64_t i = 0; i < w; i++)
                chk ^= do_direct
                    ? run_anhttp1_stream_direct(sp, payload, len, tag, mask, chunk)
                    : run_anhttp1_stream(sp, payload, len, tag, mask, chunk, batch);
            struct timespec t0, t1;
            clock_gettime(CLOCK_MONOTONIC, &t0);
            for (uint64_t i = 0; i < n; i++)
                chk ^= do_direct
                    ? run_anhttp1_stream_direct(sp, payload, len, tag, mask, chunk)
                    : run_anhttp1_stream(sp, payload, len, tag, mask, chunk, batch);
            clock_gettime(CLOCK_MONOTONIC, &t1);
            uint64_t ns = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                          (uint64_t)(t1.tv_nsec - t0.tv_nsec);
            anhttp1_stream_free(sp);
            g_sink ^= chk;
            printf("entry %u tool %s iters %llu ns %llu len %u kind %u\n",
                   idx, tname, (unsigned long long)n,
                   (unsigned long long)ns, len, tag);
        }
        if (do_ll) {
            uint64_t chk = 0;
            for (uint64_t i = 0; i < w; i++)
                chk ^= run_llhttp_stream(payload, len, tag, mask, chunk);
            struct timespec t0, t1;
            clock_gettime(CLOCK_MONOTONIC, &t0);
            for (uint64_t i = 0; i < n; i++)
                chk ^= run_llhttp_stream(payload, len, tag, mask, chunk);
            clock_gettime(CLOCK_MONOTONIC, &t1);
            uint64_t ns = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                          (uint64_t)(t1.tv_nsec - t0.tv_nsec);
            g_sink ^= chk;
            printf("entry %u tool llhttp_stream iters %llu ns %llu len %u kind %u\n",
                   idx, (unsigned long long)n, (unsigned long long)ns, len, tag);
        }
    }
    free(raw);
    return 0;
}
