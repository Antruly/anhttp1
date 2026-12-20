/* llhttp 9.5.0 strict-mode oracle for anhttp1 differential tests.
 *
 * Consumes the same record stream as build/anhttp1 (tag + u32le len + payload)
 * and prints one verdict line per record in the same format, using llhttp
 * callbacks with default (strict) settings -- no LENIENT_* flags are set.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "llhttp.h"

/* ------------------------------------------------------------------ */
/* Small growable byte buffer                                          */
/* ------------------------------------------------------------------ */

typedef struct {
  unsigned char *p;
  size_t len;
  size_t cap;
} buf_t;

static void buf_free(buf_t *b) {
  free(b->p);
  b->p = NULL;
  b->len = b->cap = 0;
}

static void buf_append(buf_t *b, const void *data, size_t n) {
  if (n == 0) return;
  if (b->len + n > b->cap) {
    size_t cap = b->cap ? b->cap : 64;
    while (cap < b->len + n) cap *= 2;
    b->p = (unsigned char *)realloc(b->p, cap);
    if (!b->p) abort();
    b->cap = cap;
  }
  memcpy(b->p + b->len, data, n);
  b->len += n;
}

/* ------------------------------------------------------------------ */
/* SHA-256 (for decoded chunked body hashes)                           */
/* ------------------------------------------------------------------ */

static uint32_t rotr32(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }

static void sha256(const unsigned char *data, size_t len, uint8_t out[32]) {
  static const uint32_t K[64] = {
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
      0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
      0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
      0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
      0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
      0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
      0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
      0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
      0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
  uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
  size_t total = ((len + 9 + 63) / 64) * 64;
  unsigned char *msg = (unsigned char *)calloc(total, 1);
  if (!msg) abort();
  if (len) memcpy(msg, data, len);
  msg[len] = 0x80;
  uint64_t bitlen = (uint64_t)len * 8;
  for (int i = 0; i < 8; i++)
    msg[total - 1 - i] = (unsigned char)(bitlen >> (8 * i));
  for (size_t off = 0; off < total; off += 64) {
    uint32_t w[64];
    for (int i = 0; i < 16; i++) {
      const unsigned char *q = msg + off + 4 * i;
      w[i] = ((uint32_t)q[0] << 24) | ((uint32_t)q[1] << 16) |
             ((uint32_t)q[2] << 8) | (uint32_t)q[3];
    }
    for (int i = 16; i < 64; i++) {
      uint32_t s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3);
      uint32_t s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = h[0], b = h[1], c = h[2], d = h[3];
    uint32_t e = h[4], f = h[5], g = h[6], hh = h[7];
    for (int i = 0; i < 64; i++) {
      uint32_t s1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
      uint32_t ch = (e & f) ^ ((~e) & g);
      uint32_t t1 = hh + s1 + ch + K[i] + w[i];
      uint32_t s0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
      uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
      uint32_t t2 = s0 + maj;
      hh = g; g = f; f = e; e = d + t1;
      d = c; c = b; b = a; a = t1 + t2;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d;
    h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
  }
  free(msg);
  for (int i = 0; i < 8; i++) {
    out[4 * i + 0] = (unsigned char)(h[i] >> 24);
    out[4 * i + 1] = (unsigned char)(h[i] >> 16);
    out[4 * i + 2] = (unsigned char)(h[i] >> 8);
    out[4 * i + 3] = (unsigned char)(h[i]);
  }
}

static void sha256_hex(const unsigned char *data, size_t len, char out[65]) {
  uint8_t d[32];
  static const char *hx = "0123456789abcdef";
  sha256(data, len, d);
  for (int i = 0; i < 32; i++) {
    out[2 * i] = hx[d[i] >> 4];
    out[2 * i + 1] = hx[d[i] & 15];
  }
  out[64] = '\0';
}

/* ------------------------------------------------------------------ */
/* FNV-1a matches src/main.anl                                         */
/* ------------------------------------------------------------------ */

static uint64_t fnv_bytes(const unsigned char *p, size_t n) {
  uint64_t h = 14695981039346656037ULL;
  for (size_t i = 0; i < n; i++) {
    h ^= (uint64_t)p[i];
    h *= 1099511628211ULL;
  }
  return h;
}

/* ------------------------------------------------------------------ */
/* Parser context and callbacks                                        */
/* ------------------------------------------------------------------ */

typedef struct {
  buf_t name;
  buf_t val;
} hdr_t;

typedef struct {
  const unsigned char *base;
  size_t total;
  int is_resp;
  int head_req;
  int connect_req;
  int is_chunk;
  int keep_trailers;
  int has_max;
  size_t max_headers;
  int cb_kind; /* 0 none, 1 field, 2 value */
  int header_started;
  int header_count;
  int too_many;
  int headers_complete;
  int message_complete;
  int stop_zero;
  int paused_by; /* 1 msg complete, 2 zero chunk */
  unsigned flags;
  uint64_t content_length;
  uint16_t status_code;
  uint8_t http_major;
  uint8_t http_minor;
  uint8_t method;
  uint8_t upgrade;
  buf_t method_buf;
  buf_t url_buf;
  buf_t reason_buf;
  buf_t body_buf;
  hdr_t *hdrs;
  size_t nh;
  size_t hcap;
  int chunk_active;
  uint64_t chunk_len;
  uint64_t chunk_got;
  int last_in_data;
  int had_error;
} ctx_t;

static void add_hdr(ctx_t *c) {
  if (c->nh == c->hcap) {
    c->hcap = c->hcap ? c->hcap * 2 : 16;
    c->hdrs = (hdr_t *)realloc(c->hdrs, c->hcap * sizeof(hdr_t));
    if (!c->hdrs) abort();
  }
  memset(&c->hdrs[c->nh], 0, sizeof(hdr_t));
  c->nh++;
}

static int cb_method(llhttp_t *p, const char *at, size_t len) {
  ctx_t *c = (ctx_t *)p->data;
  buf_append(&c->method_buf, at, len);
  return 0;
}

static int cb_url(llhttp_t *p, const char *at, size_t len) {
  ctx_t *c = (ctx_t *)p->data;
  buf_append(&c->url_buf, at, len);
  return 0;
}

static int cb_status(llhttp_t *p, const char *at, size_t len) {
  ctx_t *c = (ctx_t *)p->data;
  buf_append(&c->reason_buf, at, len);
  return 0;
}

static int cb_field(llhttp_t *p, const char *at, size_t len) {
  ctx_t *c = (ctx_t *)p->data;
  if (c->cb_kind != 1) {
    add_hdr(c);
    c->cb_kind = 1;
    if (c->has_max) {
      c->header_count++;
      if ((size_t)c->header_count > c->max_headers) {
        c->too_many = 1;
        return HPE_USER;
      }
    }
  }
  buf_append(&c->hdrs[c->nh - 1].name, at, len);
  return 0;
}

static int cb_value(llhttp_t *p, const char *at, size_t len) {
  ctx_t *c = (ctx_t *)p->data;
  if (c->cb_kind == 1) c->cb_kind = 2;
  else if (c->cb_kind == 0) {
    /* Defensive: value without field; start an empty record. */
    add_hdr(c);
    c->cb_kind = 2;
  }
  buf_append(&c->hdrs[c->nh - 1].val, at, len);
  return 0;
}

static int cb_headers_complete(llhttp_t *p) {
  ctx_t *c = (ctx_t *)p->data;
  c->headers_complete = 1;
  c->flags = p->flags;
  c->content_length = p->content_length;
  c->status_code = p->status_code;
  c->http_major = p->http_major;
  c->http_minor = p->http_minor;
  c->method = p->method;
  c->upgrade = p->upgrade;
  /* Head-request responses and 2xx CONNECT responses have no body. */
  if (c->head_req) return 1;
  if (!c->is_chunk && c->connect_req && c->status_code >= 200 &&
      c->status_code <= 299)
    return 1;
  return 0;
}

static int cb_message_complete(llhttp_t *p) {
  ctx_t *c = (ctx_t *)p->data;
  c->message_complete = 1;
  if (!c->is_chunk) {
    c->paused_by = 1;
    return HPE_PAUSED;
  }
  c->paused_by = 1;
  return HPE_PAUSED;
}

static int cb_body(llhttp_t *p, const char *at, size_t len) {
  ctx_t *c = (ctx_t *)p->data;
  if (c->is_chunk) {
    buf_append(&c->body_buf, at, len);
    c->chunk_got += len;
  }
  return 0;
}

static int cb_chunk_header(llhttp_t *p) {
  ctx_t *c = (ctx_t *)p->data;
  c->chunk_len = p->content_length;
  c->chunk_got = 0;
  c->chunk_active = 1;
  if (c->is_chunk && c->keep_trailers && p->content_length == 0) {
    c->stop_zero = 1;
    c->paused_by = 2;
    return HPE_PAUSED;
  }
  return 0;
}

static int cb_chunk_complete(llhttp_t *p) {
  ctx_t *c = (ctx_t *)p->data;
  c->chunk_active = 0;
  return 0;
}

static void ctx_init_settings(llhttp_settings_t *st) {
  llhttp_settings_init(st);
  st->on_method = cb_method;
  st->on_url = cb_url;
  st->on_status = cb_status;
  st->on_header_field = cb_field;
  st->on_header_value = cb_value;
  st->on_headers_complete = cb_headers_complete;
  st->on_body = cb_body;
  st->on_message_complete = cb_message_complete;
  st->on_chunk_header = cb_chunk_header;
  st->on_chunk_complete = cb_chunk_complete;
}

static void ctx_free(ctx_t *c) {
  buf_free(&c->method_buf);
  buf_free(&c->url_buf);
  buf_free(&c->reason_buf);
  buf_free(&c->body_buf);
  for (size_t i = 0; i < c->nh; i++) {
    buf_free(&c->hdrs[i].name);
    buf_free(&c->hdrs[i].val);
  }
  free(c->hdrs);
  memset(c, 0, sizeof(*c));
}

/* Compute the end offset of the header block (including its blank line). */
static size_t find_head_len(const unsigned char *b, size_t n) {
  size_t i = 0;
  while (i + 1 < n && b[i] == '\r' && b[i + 1] == '\n') i += 2;
  size_t j = i;
  while (j + 1 < n && !(b[j] == '\r' && b[j + 1] == '\n')) j++;
  if (j + 1 >= n) return 0;
  j += 2;
  for (;;) {
    if (j + 1 < n && b[j] == '\r' && b[j + 1] == '\n') return j + 2;
    while (j + 1 < n && !(b[j] == '\r' && b[j + 1] == '\n')) j++;
    if (j + 1 >= n) return 0;
    j += 2;
  }
}

static int map_error(ctx_t *c, llhttp_t *p, llhttp_errno_t e, int is_chunk) {
  const char *reason = llhttp_get_error_reason(p);
  if (!reason) reason = "";
  const char *ep = llhttp_get_error_pos(p);
  if (is_chunk) return 14;
  if (e == HPE_USER) return c->too_many ? 8 : 99;
  switch (e) {
    case HPE_INVALID_METHOD:
      return 1;
    case HPE_INVALID_URL:
      return 2;
    case HPE_INVALID_CONSTANT:
      return c->is_resp ? 4 : 3;
    case HPE_INVALID_VERSION:
      if (strstr(reason, "Expected HTTP")) return 3;
      if (strstr(reason, "Invalid")) return 3;
      if (ep && ep > (const char *)c->base) {
        if (ep[-1] == '\n' || ep[-1] == '\r') return 5;
      }
      if (ep && (*ep == '\r' || *ep == '\n')) return 5;
      return 3;
    case HPE_INVALID_STATUS:
      return 4;
    case HPE_LF_EXPECTED:
    case HPE_CR_EXPECTED:
      return 5;
    case HPE_STRICT:
      return 5;
    case HPE_INVALID_HEADER_TOKEN: {
      if (strstr(reason, "Unexpected whitespace after header value")) return 6;
      if (strstr(reason, "Invalid header token")) return 6;
      if (strstr(reason, "Invalid header field char")) {
        if (ep && ep > (const char *)c->base &&
            (ep[-1] == '\n' || ep[-1] == '\r'))
          return 5;
        return 6;
      }
      if (strstr(reason, "header value char")) {
        if (ep && ep >= (const char *)c->base + 2 &&
            (ep[-1] == '\t' || ep[-1] == ' ') && ep[-2] == '\n')
          return 6;
        if (ep && ep >= (const char *)c->base + 2 && ep[-1] == '\n' &&
            ep[-2] == ':')
          return 5;
        return 7;
      }
      return 6;
    }
    case HPE_INVALID_CONTENT_LENGTH:
      if (strstr(reason, "Transfer-Encoding")) return 11;
      return 9;
    case HPE_UNEXPECTED_CONTENT_LENGTH:
      return 9;
    case HPE_INVALID_TRANSFER_ENCODING:
      if (strstr(reason, "Content-Length")) return 11;
      return 10;
    case HPE_INVALID_CHUNK_SIZE:
      return 14;
    case HPE_UNEXPECTED_SPACE:
      return 6;
    default:
      return 99;
  }
}

static void trim_ows(const unsigned char **p, size_t *n) {
  size_t s = 0, e = *n;
  while (s < e && ((*p)[s] == ' ' || (*p)[s] == '\t')) s++;
  while (e > s && ((*p)[e - 1] == ' ' || (*p)[e - 1] == '\t')) e--;
  *p += s;
  *n = e - s;
}

static void emit_parse_line(ctx_t *c, llhttp_errno_t e) {
  int is_err = 0;
  int mapped = 0;
  int ok = (e == HPE_OK || e == HPE_PAUSED || e == HPE_PAUSED_UPGRADE);
  if (!ok) {
    is_err = 1;
    mapped = map_error(c, NULL, e, 0);
  }
  if (is_err) {
    printf("P status=E err=%d head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n",
           mapped);
    return;
  }
  if (!c->headers_complete) {
    printf("P status=P err=0 head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n");
    return;
  }
  size_t head_len = find_head_len(c->base, c->total);
  unsigned bk = 0;
  uint64_t bl = 0;
  if (!c->is_resp) {
    if (c->flags & F_CHUNKED) {
      bk = 2;
    } else if (c->flags & F_CONTENT_LENGTH) {
      bk = 1;
      bl = c->content_length;
    }
  } else {
    int skip_body = c->head_req ||
                    (c->status_code >= 100 && c->status_code <= 199) ||
                    c->status_code == 204 || c->status_code == 304 ||
                    (c->connect_req && c->status_code >= 200 &&
                     c->status_code <= 299);
    if (skip_body) {
      bk = 0;
    } else if (c->flags & F_CHUNKED) {
      bk = 2;
    } else if (c->flags & F_TRANSFER_ENCODING) {
      bk = 3;
    } else if (c->flags & F_CONTENT_LENGTH) {
      bk = 1;
      bl = c->content_length;
    } else {
      bk = 3;
    }
  }

  const unsigned char *method_p = c->method_buf.p;
  size_t method_n = c->method_buf.len;
  if (c->is_resp) {
    method_p = (const unsigned char *)"";
    method_n = 0;
  } else if (method_n == 0) {
    const char *mn = llhttp_method_name((llhttp_method_t)c->method);
    if (!mn) mn = "";
    method_p = (const unsigned char *)mn;
    method_n = strlen(mn);
  }
  const unsigned char *url_p = c->url_buf.p;
  size_t url_n = c->is_resp ? 0 : c->url_buf.len;
  const unsigned char *reason_p = c->reason_buf.p;
  size_t reason_n = c->is_resp ? c->reason_buf.len : 0;

  uint64_t hh = 14695981039346656037ULL;
  for (size_t i = 0; i < c->nh; i++) {
    const unsigned char *np = c->hdrs[i].name.p;
    size_t nn = c->hdrs[i].name.len;
    const unsigned char *vp = c->hdrs[i].val.p;
    size_t vn = c->hdrs[i].val.len;
    trim_ows(&vp, &vn);
    for (size_t j = 0; j < nn; j++) {
      hh ^= (uint64_t)np[j];
      hh *= 1099511628211ULL;
    }
    hh ^= 31ULL;
    hh *= 1099511628211ULL;
    for (size_t j = 0; j < vn; j++) {
      hh ^= (uint64_t)vp[j];
      hh *= 1099511628211ULL;
    }
    hh ^= 30ULL;
    hh *= 1099511628211ULL;
  }

  printf("P status=C err=0 head=%zu body=%u:%llu nh=%zu "
         "m=%zu:%llx t=%zu:%llx r=%zu:%llx code=%u minor=%u hh=%llx\n",
         head_len, bk, (unsigned long long)bl, c->nh, method_n,
         (unsigned long long)fnv_bytes(method_p, method_n), url_n,
         (unsigned long long)fnv_bytes(url_p, url_n), reason_n,
         (unsigned long long)fnv_bytes(reason_p, reason_n),
         c->is_resp ? (unsigned)c->status_code : 0u,
         (unsigned)c->http_minor,
         (unsigned long long)hh);
}

/* Run a head parse for tag 0/1/2/3 on payload. */
static size_t g_rec_idx = 0;
static const unsigned char *g_dbg_base = NULL;
static void debug_err(llhttp_t *p, llhttp_errno_t e, int mapped) {
  if (!getenv("LLHTTP_ORACLE_DEBUG")) return;
  const char *r = llhttp_get_error_reason(p);
  const char *ep = llhttp_get_error_pos(p);
  fprintf(stderr, "DBG %zu raw=%s mapped=%d reason=%s pos_off=%ld\n", g_rec_idx,
          llhttp_errno_name(e), mapped, r ? r : "",
          ep ? (long)(ep - (const char *)g_dbg_base) : -1L);
}
static void handle_parse(int tag, const unsigned char *payload, size_t len) {
  ctx_t c;
  memset(&c, 0, sizeof(c));
  c.base = payload;
  c.total = len;
  c.is_resp = (tag == 1 || tag == 2 || tag == 3);
  c.head_req = (tag == 2);
  c.connect_req = (tag == 3);
  llhttp_settings_t st;
  ctx_init_settings(&st);
  llhttp_t p;
  llhttp_init(&p, c.is_resp ? HTTP_RESPONSE : HTTP_REQUEST, &st);
  p.data = &c;
  if (c.connect_req) p.method = HTTP_CONNECT;
  llhttp_errno_t e = llhttp_execute(&p, (const char *)payload, len);
  if (e != HPE_OK && e != HPE_PAUSED && e != HPE_PAUSED_UPGRADE) {
    int mapped = map_error(&c, &p, e, 0);
    g_dbg_base = payload;
    debug_err(&p, e, mapped);
    printf("P status=E err=%d head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n",
           mapped);
    ctx_free(&c);
    return;
  }
  emit_parse_line(&c, e);
  ctx_free(&c);
}

/* Run a request parse with last_len/max_headers options (tag 4). */
static void handle_parse_opts(const unsigned char *payload, size_t len) {
  if (len < 8) {
    printf("P status=P err=0 head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n");
    return;
  }
  uint32_t last_len = (uint32_t)payload[0] | ((uint32_t)payload[1] << 8) |
                      ((uint32_t)payload[2] << 16) |
                      ((uint32_t)payload[3] << 24);
  uint32_t max_headers = (uint32_t)payload[4] | ((uint32_t)payload[5] << 8) |
                         ((uint32_t)payload[6] << 16) |
                         ((uint32_t)payload[7] << 24);
  const unsigned char *sub = payload + 8;
  size_t n = len - 8;
  if (last_len > 0 && (size_t)last_len <= n) {
    int found = 0;
    size_t start = last_len < 3 ? 3 : last_len;
    for (size_t i = start; i < n; i++) {
      if (sub[i - 3] == '\r' && sub[i - 2] == '\n' && sub[i - 1] == '\r' &&
          sub[i] == '\n') {
        found = 1;
        break;
      }
    }
    if (!found) {
      printf("P status=P err=0 head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
             "code=0 minor=0 hh=0\n");
      return;
    }
  }
  ctx_t c;
  memset(&c, 0, sizeof(c));
  c.base = sub;
  c.total = n;
  c.has_max = 1;
  c.max_headers = max_headers;
  llhttp_settings_t st;
  ctx_init_settings(&st);
  llhttp_t p;
  llhttp_init(&p, HTTP_REQUEST, &st);
  p.data = &c;
  llhttp_errno_t e = llhttp_execute(&p, (const char *)sub, n);
  if (e != HPE_OK && e != HPE_PAUSED && e != HPE_PAUSED_UPGRADE) {
    int mapped = map_error(&c, &p, e, 0);
    g_dbg_base = sub;
    debug_err(&p, e, mapped);
    printf("P status=E err=%d head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n",
           mapped);
    ctx_free(&c);
    return;
  }
  emit_parse_line(&c, e);
  ctx_free(&c);
}

/* ------------------------------------------------------------------ */
/* Chunked decode comparison (tags 5/6/8/9)                            */
/* ------------------------------------------------------------------ */

static const char CHUNK_PREFIX[] =
    "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n";
#define CHUNK_PREFIX_LEN (sizeof(CHUNK_PREFIX) - 1)

/* Reads the next split piece; returns 1 if a piece was read. */
static void emit_chunk_one(const unsigned char *payload, size_t len, int keep) {
  ctx_t c;
  memset(&c, 0, sizeof(c));
  c.is_chunk = 1;
  c.keep_trailers = keep;
  llhttp_settings_t st;
  ctx_init_settings(&st);
  llhttp_t p;
  llhttp_init(&p, HTTP_RESPONSE, &st);
  p.data = &c;

  size_t total = CHUNK_PREFIX_LEN + len;
  unsigned char *full = (unsigned char *)malloc(total ? total : 1);
  if (!full) abort();
  memcpy(full, CHUNK_PREFIX, CHUNK_PREFIX_LEN);
  if (len) memcpy(full + CHUNK_PREFIX_LEN, payload, len);
  c.base = full;
  c.total = total;

  llhttp_errno_t e = llhttp_execute(&p, (const char *)full, total);
  int bad = (e != HPE_OK && e != HPE_PAUSED && e != HPE_PAUSED_UPGRADE);
  int done = (c.paused_by == 1 || c.paused_by == 2);
  int in_data = 0;
  size_t out = c.body_buf.len;
  size_t rest = 0;
  if (bad) {
    printf("K status=invalid out=0 rest=0 sha=- in_data=0\n");
    free(full);
    ctx_free(&c);
    return;
  }
  if (done) {
    const char *ep = llhttp_get_error_pos(&p);
    size_t consumed_full = (size_t)(ep - (const char *)full);
    size_t consumed_payload = consumed_full >= CHUNK_PREFIX_LEN
                                  ? consumed_full - CHUNK_PREFIX_LEN
                                  : 0;
    if (consumed_payload > len) consumed_payload = len;
    rest = len - consumed_payload;
  } else {
    in_data = c.chunk_active && c.chunk_got < c.chunk_len;
  }
  char sha[65];
  sha256_hex(c.body_buf.p, c.body_buf.len, sha);
  printf("K status=%s out=%zu rest=%zu sha=%s in_data=%d\n",
         done ? "done" : "more", out, rest, sha, in_data);
  free(full);
  ctx_free(&c);
}

/* Read split pieces from payload into an array of ptr/len. */
typedef struct {
  const unsigned char *p;
  size_t n;
} piece_t;

static int parse_split(const unsigned char *payload, size_t len, piece_t **out,
                       size_t *out_n) {
  if (len < 4) return 0;
  uint32_t np = (uint32_t)payload[0] | ((uint32_t)payload[1] << 8) |
                ((uint32_t)payload[2] << 16) | ((uint32_t)payload[3] << 24);
  piece_t *ps = (piece_t *)calloc(np ? np : 1, sizeof(piece_t));
  if (!ps) abort();
  size_t pos = 4;
  for (uint32_t i = 0; i < np; i++) {
    if (pos + 4 > len) { free(ps); return 0; }
    uint32_t pl = (uint32_t)payload[pos] | ((uint32_t)payload[pos + 1] << 8) |
                  ((uint32_t)payload[pos + 2] << 16) |
                  ((uint32_t)payload[pos + 3] << 24);
    pos += 4;
    if (pos + pl > len) { free(ps); return 0; }
    ps[i].p = payload + pos;
    ps[i].n = pl;
    pos += pl;
  }
  *out = ps;
  *out_n = np;
  return 1;
}

static void emit_chunk_split(const unsigned char *payload, size_t len,
                             int keep) {
  piece_t *ps = NULL;
  size_t np = 0;
  if (!parse_split(payload, len, &ps, &np)) {
    printf("K split status=invalid out=0 rest=0 sha=- restsha=%s in_data=0\n",
           "");
    free(ps);
    return;
  }
  ctx_t c;
  memset(&c, 0, sizeof(c));
  c.is_chunk = 1;
  c.keep_trailers = keep;
  llhttp_settings_t st;
  ctx_init_settings(&st);
  llhttp_t p;
  llhttp_init(&p, HTTP_RESPONSE, &st);
  p.data = &c;

  /* Feed the synthetic head once with no body bytes. */
  llhttp_errno_t eh = llhttp_execute(&p, CHUNK_PREFIX, CHUNK_PREFIX_LEN);
  if (eh != HPE_OK) {
    printf("K split status=invalid out=0 rest=0 sha=- restsha=%s in_data=0\n",
           "");
    free(ps);
    ctx_free(&c);
    return;
  }

  buf_t acc;
  buf_t tail;
  memset(&acc, 0, sizeof(acc));
  memset(&tail, 0, sizeof(tail));
  int status = 0; /* 0 more, 1 done, 2 invalid */
  int in_data = 0;
  int last_was_in_data = 0;
  for (size_t i = 0; i < np; i++) {
    size_t before = c.body_buf.len;
    int prev_in_data = last_was_in_data;
    llhttp_errno_t e = llhttp_execute(&p, (const char *)ps[i].p, ps[i].n);
    size_t produced = c.body_buf.len - before;
    int bad = (e != HPE_OK && e != HPE_PAUSED && e != HPE_PAUSED_UPGRADE);
    if (bad) {
      status = 2;
      in_data = prev_in_data;
      break;
    }
    int done = (c.paused_by == 1 || c.paused_by == 2);
    /* Commit body bytes produced by this successful piece. */
    if (produced) buf_append(&acc, c.body_buf.p + before, produced);
    if (done) {
      const char *ep = llhttp_get_error_pos(&p);
      size_t consumed = (size_t)(ep - (const char *)ps[i].p);
      if (consumed > ps[i].n) consumed = ps[i].n;
      for (size_t k = consumed; k < ps[i].n; k++)
        buf_append(&tail, ps[i].p + k, 1);
      for (size_t j = i + 1; j < np; j++)
        buf_append(&tail, ps[j].p, ps[j].n);
      status = 1;
      in_data = 0;
      break;
    } else {
      in_data = c.chunk_active && c.chunk_got < c.chunk_len;
      last_was_in_data = in_data;
    }
  }
  char sha[65];
  char rsha[65];
  if (status == 2) {
    strcpy(sha, "-");
  } else {
    sha256_hex(acc.p, acc.len, sha);
  }
  sha256_hex(tail.p, tail.len, rsha);
  printf("K split status=%s out=%zu rest=%zu sha=%s restsha=%s in_data=%d\n",
         status == 1 ? "done" : (status == 0 ? "more" : "invalid"),
         acc.len, tail.len, sha, rsha, in_data);
  free(tail.p);
  free(ps);
  ctx_free(&c);
}

/* ------------------------------------------------------------------ */
/* Stream tags 7 (request) and 10 (response)                           */
/* ------------------------------------------------------------------ */

static void handle_stream(const unsigned char *payload, size_t len,
                          int is_resp) {
  piece_t *ps = NULL;
  size_t np = 0;
  if (!parse_split(payload, len, &ps, &np)) {
    printf("P status=P err=0 head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n");
    free(ps);
    return;
  }
  buf_t all;
  memset(&all, 0, sizeof(all));
  for (size_t i = 0; i < np; i++) buf_append(&all, ps[i].p, ps[i].n);
  /* The accumulated buffer is parsed one-shot. */
  ctx_t c;
  memset(&c, 0, sizeof(c));
  c.base = all.p;
  c.total = all.len;
  c.is_resp = is_resp;
  llhttp_settings_t st;
  ctx_init_settings(&st);
  llhttp_t p;
  llhttp_init(&p, is_resp ? HTTP_RESPONSE : HTTP_REQUEST, &st);
  p.data = &c;
  llhttp_errno_t e =
      llhttp_execute(&p, (const char *)(all.p ? all.p : (unsigned char *)""),
                     all.len);
  if (e != HPE_OK && e != HPE_PAUSED && e != HPE_PAUSED_UPGRADE) {
    int mapped = map_error(&c, &p, e, 0);
    printf("P status=E err=%d head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 "
           "code=0 minor=0 hh=0\n",
           mapped);
  } else {
    emit_parse_line(&c, e);
  }
  ctx_free(&c);
  buf_free(&all);
  free(ps);
}

/* ------------------------------------------------------------------ */
/* Main record loop                                                    */
/* ------------------------------------------------------------------ */

static uint32_t rd32(const unsigned char *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
         ((uint32_t)p[3] << 24);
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
    if (got == 0) break;
  }
  size_t pos = 0;
  while (pos + 5 <= len) {
    int tag = data[pos++];
    uint32_t plen = rd32(data + pos);
    pos += 4;
    if (pos + plen > len) break;
    const unsigned char *payload = data + pos;
    pos += plen;
    g_rec_idx++;
    g_dbg_base = payload;
    switch (tag) {
      case 0:
      case 1:
      case 2:
      case 3:
        handle_parse(tag, payload, plen);
        break;
      case 4:
        handle_parse_opts(payload, plen);
        break;
      case 5:
        emit_chunk_one(payload, plen, 0);
        break;
      case 8:
        emit_chunk_one(payload, plen, 1);
        break;
      case 6:
        emit_chunk_split(payload, plen, 0);
        break;
      case 9:
        emit_chunk_split(payload, plen, 1);
        break;
      case 7:
        handle_stream(payload, plen, 0);
        break;
      case 10:
        handle_stream(payload, plen, 1);
        break;
      default:
        break;
    }
  }
  free(data);
  return 0;
}
