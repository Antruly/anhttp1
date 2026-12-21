/* Full-message llhttp 9.5.0 event-trace oracle for anhttp1 streaming tests.
 * Bundle: u32 count; per record: u32 tag (0 req, 1 resp), u32 lenient_mask,
 * u32 mode (bit0 skip_body, bit1 connect_request), u32 len, payload bytes.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "llhttp.h"

static uint32_t rd32(const unsigned char *p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
         ((uint32_t)p[3] << 24);
}

static void tok_hex(const char *name, const char *d, size_t n) {
  printf("%s:", name);
  const unsigned char *u = (const unsigned char *)d;
  for (size_t i = 0; i < n; i++) printf("%02x", u[i]);
  printf(" ");
}

typedef struct {
  int skip_body;
  int connect_req;
  llhttp_t *p;
} ctx_t;

static int on_begin(llhttp_t *p) { (void)p; printf("MB "); return 0; }
static int on_protocol(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("P", a, n); return 0; }
static int on_url(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("U", a, n); return 0; }
static int on_status(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("S", a, n); return 0; }
static int on_method(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("M", a, n); return 0; }
static int on_version(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("V", a, n); return 0; }
static int on_field(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("HF", a, n); return 0; }
static int on_value(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("HV", a, n); return 0; }
static int on_hc(llhttp_t *p) {
  printf("HC:%u,%x,%u,%llu,%u,%u.%u ", (unsigned)p->method, (unsigned)p->flags,
         (unsigned)p->status_code, (unsigned long long)p->content_length,
         (unsigned)p->upgrade, (unsigned)p->http_major,
         (unsigned)p->http_minor);
  ctx_t *c = (ctx_t *)p->data;
  if (c && c->skip_body) return 1;
  return 0;
}
static int on_body(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("B", a, n); return 0; }
static int on_chunk_header(llhttp_t *p) {
  printf("CH:%llu ", (unsigned long long)p->content_length);
  return 0;
}
static int on_chunk_complete(llhttp_t *p) { (void)p; printf("CC "); return 0; }
static int on_ext_name(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("XN", a, n); return 0; }
static int on_ext_val(llhttp_t *p, const char *a, size_t n) { (void)p; tok_hex("XV", a, n); return 0; }
static int on_mc(llhttp_t *p) {
  printf("MC:%x ", (unsigned)p->flags);
  return 0;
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
  llhttp_settings_t st;
  llhttp_settings_init(&st);
  st.on_message_begin = on_begin;
  st.on_protocol = on_protocol;
  st.on_url = on_url;
  st.on_status = on_status;
  st.on_method = on_method;
  st.on_version = on_version;
  st.on_header_field = on_field;
  st.on_header_value = on_value;
  st.on_headers_complete = on_hc;
  st.on_body = on_body;
  st.on_chunk_header = on_chunk_header;
  st.on_chunk_complete = on_chunk_complete;
  st.on_chunk_extension_name = on_ext_name;
  st.on_chunk_extension_value = on_ext_val;
  st.on_message_complete = on_mc;

  for (uint32_t i = 0; i < count; i++) {
    if (pos + 16 > len) break;
    uint32_t tag = rd32(data + pos); pos += 4;
    uint32_t flags = rd32(data + pos); pos += 4;
    uint32_t mode = rd32(data + pos); pos += 4;
    uint32_t plen = rd32(data + pos); pos += 4;
    if (pos + plen > len) break;
    const unsigned char *payload = data + pos;
    pos += plen;
    ctx_t c;
    c.skip_body = (mode & 1) != 0;
    c.connect_req = (mode & 2) != 0;
    llhttp_t p;
    llhttp_init(&p, tag == 0 ? HTTP_REQUEST : HTTP_RESPONSE, &st);
    p.data = &c;
    c.p = &p;
    p.lenient_flags = (uint16_t)flags;
    if (c.connect_req) p.method = HTTP_CONNECT;
    if (mode & 4) p.method = HTTP_HEAD;
    llhttp_errno_t e = HPE_OK;
    uint64_t epos = 0;
    if (mode & 8) {
      size_t off = 0;
      uint64_t stream_off = 0;
      if (plen < 4) { free(data); return 2; }
      uint32_t nch = rd32(payload + off); off += 4;
      for (uint32_t ci = 0; ci < nch && e == HPE_OK; ci++) {
        if (off + 4 > plen) break;
        uint32_t cl = rd32(payload + off); off += 4;
        if (off + cl > plen) cl = (uint32_t)(plen - off);
        const char *base = (const char *)(payload + off);
        e = llhttp_execute(&p, base, cl);
        if (e != HPE_OK) {
          const char *ep = llhttp_get_error_pos(&p);
          epos = stream_off + (ep && ep >= base ? (uint64_t)(ep - base) : 0);
        } else {
          stream_off += cl;
        }
        off += cl;
      }
    } else {
      e = llhttp_execute(&p, (const char *)payload, plen);
      const char *ep = llhttp_get_error_pos(&p);
      epos = (e == HPE_OK) ? 0 : (ep ? (uint64_t)(ep - (const char *)payload) : 0);
    }
    printf("END:%d:%llu ", (int)e, (unsigned long long)epos);
    llhttp_errno_t fe = llhttp_finish(&p);
    printf("FIN:%d\n", (int)fe);
  }
  free(data);
  return 0;
}
