/* Streaming C ABI event-trace probe (mirrors llhttp_stream_oracle tokens). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "anhttp1.h"

static uint32_t rd32(const unsigned char *p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
         ((uint32_t)p[3] << 24);
}
static void tok_hex(const char *name, const uint8_t *d, size_t n) {
  printf("%s:", name);
  for (size_t i = 0; i < n; i++) printf("%02x", d[i]);
  printf(" ");
}
static void emit_event(const anhttp1_event *evp) {
  anhttp1_event ev = *evp;
  switch (ev.type) {
    case ANHTTP1_EVT_MESSAGE_BEGIN: printf("MB "); break;
    case ANHTTP1_EVT_METHOD: tok_hex("M", ev.data, ev.len); break;
    case ANHTTP1_EVT_URL: tok_hex("U", ev.data, ev.len); break;
    case ANHTTP1_EVT_STATUS: tok_hex("S", ev.data, ev.len); break;
    case ANHTTP1_EVT_PROTOCOL: tok_hex("P", ev.data, ev.len); break;
    case ANHTTP1_EVT_VERSION: tok_hex("V", ev.data, ev.len); break;
    case ANHTTP1_EVT_HEADER_FIELD:
    case ANHTTP1_EVT_TRAILER_FIELD: tok_hex("HF", ev.data, ev.len); break;
    case ANHTTP1_EVT_HEADER_VALUE:
    case ANHTTP1_EVT_TRAILER_VALUE: tok_hex("HV", ev.data, ev.len); break;
    case ANHTTP1_EVT_HEADERS_COMPLETE: {
      uint64_t a2 = ev.aux2;
      unsigned status = (unsigned)((a2 >> 32) & 0xffff);
      unsigned upgrade = (unsigned)((a2 >> 16) & 0xffff);
      unsigned major = (unsigned)((a2 >> 8) & 0xff);
      unsigned minor = (unsigned)(a2 & 0xff);
      printf("HC:%u,%x,%u,%llu,%u,%u.%u ", ev.method, ev.flags, status,
             (unsigned long long)ev.aux, upgrade, major, minor);
      break;
    }
    case ANHTTP1_EVT_BODY: tok_hex("B", ev.data, ev.len); break;
    case ANHTTP1_EVT_CHUNK_HEADER:
      printf("CH:%llu ", (unsigned long long)ev.aux); break;
    case ANHTTP1_EVT_CHUNK_COMPLETE: printf("CC "); break;
    case ANHTTP1_EVT_CHUNK_EXTENSION_NAME: tok_hex("XN", ev.data, ev.len); break;
    case ANHTTP1_EVT_CHUNK_EXTENSION_VALUE: tok_hex("XV", ev.data, ev.len); break;
    case ANHTTP1_EVT_MESSAGE_COMPLETE:
      printf("MC:%x ", ev.flags); break;
    default: break;
  }
}

static void drain(anhttp1_stream s) {
  anhttp1_event ev;
  while (anhttp1_stream_event_next(s, &ev) == 1) emit_event(&ev);
}

static void emit_events(const anhttp1_event *evs, size_t n) {
  for (size_t i = 0; i < n; i++) emit_event(&evs[i]);
}
int main(void) {
  size_t cap = 1 << 16, len = 0;
  unsigned char *data = (unsigned char *)malloc(cap);
  if (!data) return 2;
  for (;;) {
    if (len == cap) {
      cap *= 2;
      data = (unsigned char *)realloc(data, cap);
      if (!data) return 2;
    }
    size_t got = fread(data + len, 1, cap - len, stdin);
    len += got;
    if (!got) break;
  }
  size_t pos = 0;
  if (pos + 4 > len) return 0;
  uint32_t count = rd32(data + pos);
  pos += 4;
  for (uint32_t i = 0; i < count; i++) {
    if (pos + 16 > len) break;
    uint32_t tag = rd32(data + pos); pos += 4;
    uint32_t flags = rd32(data + pos); pos += 4;
    uint32_t mode = rd32(data + pos); pos += 4;
    uint32_t plen = rd32(data + pos); pos += 4;
    if (pos + plen > len) break;
    const unsigned char *payload = data + pos;
    pos += plen;
    const char *direnv = getenv("ANHTTP1_DIRECT");
    int direct = direnv != NULL && direnv[0] != '\0' && direnv[0] != '0';
    anhttp1_stream s = direct ? anhttp1_stream_new_direct(tag == 0 ? 1 : 2)
                              : anhttp1_stream_new(tag == 0 ? 1 : 2);
    anhttp1_stream_set_lenient_mask(s, flags);
    if (mode & 1) anhttp1_stream_set_skip_body(s, true);
    if (mode & 2) anhttp1_stream_set_connect_request(s, true);
    if (mode & 4) anhttp1_stream_set_method(s, ANHTTP1_METHOD_HEAD);
    size_t consumed = 0;
    int64_t rc = 0;
    if (mode & 8) {
      size_t off = 0;
      if (plen < 4) { anhttp1_stream_free(s); free(data); return 2; }
      uint32_t nch = rd32(payload + off); off += 4;
      for (uint32_t ci = 0; ci < nch; ci++) {
        if (off + 4 > plen) break;
        uint32_t cl = rd32(payload + off); off += 4;
        if (off + cl > plen) cl = (uint32_t)(plen - off);
        if (direct) {
          const anhttp1_event *evs = NULL;
          size_t ne = 0;
          rc = anhttp1_stream_feed_direct(s, payload + off, cl, &consumed,
                                          &evs, &ne);
          emit_events(evs, ne);
        } else {
          rc = anhttp1_stream_feed(s, payload + off, cl, &consumed);
          drain(s);
        }
        off += cl;
        if (rc != 0) break;
      }
    } else {
      if (direct) {
        const anhttp1_event *evs = NULL;
        size_t ne = 0;
        rc = anhttp1_stream_feed_direct(s, payload, plen, &consumed, &evs, &ne);
        emit_events(evs, ne);
      } else {
        rc = anhttp1_stream_feed(s, payload, plen, &consumed);
        drain(s);
      }
    }
    int64_t err = anhttp1_stream_errno(s);
    uint64_t epos = anhttp1_stream_error_pos(s);
    (void)rc;
    printf("END:%lld:%llu ", (long long)err, (unsigned long long)epos);
    int64_t fr = 0;
    if (direct) {
      const anhttp1_event *evs = NULL;
      size_t ne = 0;
      fr = anhttp1_stream_finish_direct(s, &evs, &ne);
      emit_events(evs, ne);
    } else {
      fr = anhttp1_stream_finish(s);
      drain(s);
    }
    printf("FIN:%lld\n", (long long)fr);
    anhttp1_stream_free(s);
  }
  free(data);
  return 0;
}
