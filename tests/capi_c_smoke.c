/* C11 smoke test for the anhttp1 C ABI shared library. */
#include "anhttp1.h"

#include <stdio.h>
#include <string.h>

static int checks = 0;

#define CHECK(cond, what)                                                    \
    do {                                                                     \
        checks++;                                                            \
        if (!(cond)) {                                                       \
            fprintf(stderr, "capi_c_smoke FAIL: %s (line %d)\n", (what),     \
                    __LINE__);                                               \
            return 1;                                                        \
        }                                                                    \
    } while (0)

int main(void) {
    static const char req[] =
        "POST /up HTTP/1.1\r\nHost: example.com\r\nContent-Length: 5\r\n"
        "X-Test:  value \r\n\r\nhello";
    int64_t h = anhttp1_parse_request((const uint8_t *)req, strlen(req), 100);
    CHECK(h > 0, "parse request handle");
    CHECK(anhttp1_result_status(h) == ANHTTP1_STATUS_COMPLETE, "status complete");
    CHECK(anhttp1_result_err(h) == ANHTTP1_PARSE_ERR_NONE, "err none");
    CHECK(anhttp1_result_method_len(h) == 4, "method len");
    CHECK(anhttp1_result_target_len(h) == 3, "target len");
    CHECK(anhttp1_result_minor_version(h) == 1, "minor 1");
    CHECK(anhttp1_result_body_kind(h) == ANHTTP1_BODY_LENGTH, "body kind length");
    CHECK(anhttp1_result_body_len(h) == 5, "body len 5");
    CHECK(anhttp1_result_body_off(h) == anhttp1_result_head_len(h), "body off");
    CHECK(anhttp1_result_header_count(h) == 3, "header count 3");

    uint8_t out[64];
    size_t n = 0;
    CHECK(anhttp1_result_method(h, out, sizeof(out), &n) == ANHTTP1_OK && n == 4 &&
              memcmp(out, "POST", 4) == 0,
          "copy method");
    CHECK(anhttp1_result_header_name(h, 1, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 14 && memcmp(out, "Content-Length", 14) == 0,
          "copy header name");
    CHECK(anhttp1_result_header_value(h, 2, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 5 && memcmp(out, "value", 5) == 0 && out[5] == '\0',
          "copy header value trimmed + NUL");
    memset(out, 0xAA, sizeof(out));
    CHECK(anhttp1_result_header_value(h, 2, out, 5, &n) == ANHTTP1_OK && n == 5 &&
              memcmp(out, "value", 5) == 0 && out[5] == 0xAA,
          "exact cap without NUL");
    n = 99;
    CHECK(anhttp1_result_header_value(h, 2, out, 3, &n) ==
                  ANHTTP1_ERR_BUFFER_TOO_SMALL &&
              n == 5,
          "too small reports required");
    n = 99;
    CHECK(anhttp1_result_header_value(h, 2, NULL, 0, &n) ==
                  ANHTTP1_ERR_BUFFER_TOO_SMALL &&
              n == 5,
          "size query");
    CHECK(anhttp1_result_header_value(h, 9, out, sizeof(out), &n) ==
                  ANHTTP1_ERR_NO_HEADER &&
              n == 0,
          "header index out of range");
    CHECK(anhttp1_result_header_value(h, 0, NULL, 4, &n) ==
                  ANHTTP1_ERR_INVALID_ARGUMENT,
          "NULL out with cap");
    CHECK(anhttp1_result_header_value(h, 0, out, sizeof(out), NULL) ==
                  ANHTTP1_ERR_INVALID_ARGUMENT,
          "NULL out_len");
    CHECK(anhttp1_error_name(ANHTTP1_PARSE_ERR_HOST, out, sizeof(out), &n) ==
                  ANHTTP1_OK &&
              n == 24 && memcmp(out, "missing or repeated Host", 24) == 0,
          "error name");

    char buf[256];
    memcpy(buf, req, strlen(req));
    int64_t h2 = anhttp1_parse_request((const uint8_t *)buf, strlen(req), 100);
    CHECK(h2 > 0, "parse mutable buffer");
    memset(buf, 'X', sizeof(buf));
    CHECK(anhttp1_result_header_name(h2, 0, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 4 && memcmp(out, "Host", 4) == 0,
          "result owns input copy");
    anhttp1_result_free(h2);

    int64_t bad = anhttp1_parse_request((const uint8_t *)"GET / HTTP/1.1\r\n\r\n",
                                        strlen("GET / HTTP/1.1\r\n\r\n"), 100);
    CHECK(bad > 0 && anhttp1_result_status(bad) == ANHTTP1_STATUS_ERROR &&
              anhttp1_result_err(bad) == ANHTTP1_PARSE_ERR_HOST &&
              anhttp1_result_head_len(bad) == 0,
          "parse error result");
    anhttp1_result_free(bad);

    int64_t part = anhttp1_parse_request((const uint8_t *)"GET / HTTP/1.1\r\n",
                                         strlen("GET / HTTP/1.1\r\n"), 100);
    CHECK(part > 0 && anhttp1_result_status(part) == ANHTTP1_STATUS_PARTIAL &&
              anhttp1_result_body_off(part) == 0,
          "partial result");
    anhttp1_result_free(part);
    CHECK(anhttp1_parse_request(NULL, 3, 100) == 0, "NULL data invalid");
    CHECK(anhttp1_result_status(0) == -1 && anhttp1_result_err(0) == -1,
          "invalid handle sentinels");
    anhttp1_result_free(0);
    anhttp1_result_free(-3);

    static const char resp[] =
        "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n";
    int64_t rh = anhttp1_parse_response((const uint8_t *)resp, strlen(resp), 100,
                                        true, false);
    CHECK(rh > 0 && anhttp1_result_http_status(rh) == 200 &&
              anhttp1_result_body_kind(rh) == ANHTTP1_BODY_EMPTY &&
              anhttp1_result_reason(rh, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 2 && memcmp(out, "OK", 2) == 0,
          "HEAD response framing");
    anhttp1_result_free(rh);

    static const char chunk[] = "5\r\nhello\r\n0\r\nX-T: 1\r\n\r\nNEXT";
    size_t rest = 0;
    CHECK(anhttp1_chunked_decode((const uint8_t *)chunk, strlen(chunk), out,
                                 sizeof(out), &n, &rest) == ANHTTP1_OK &&
              n == 5 && memcmp(out, "hello", 5) == 0 && rest == 4,
          "chunked one-shot");
    CHECK(anhttp1_chunked_decode((const uint8_t *)"5\nhello\r\n0\r\n\r\n", 16,
                                 out, sizeof(out), &n, &rest) ==
              ANHTTP1_ERR_CHUNKED,
          "chunked invalid");
    int64_t dec = anhttp1_chunked_new(false);
    CHECK(dec > 0, "chunked decoder new");
    CHECK(anhttp1_chunked_feed(dec, (const uint8_t *)"5\r\nhe", 5, NULL, 0, &n,
                               &rest) == ANHTTP1_ERR_BUFFER_TOO_SMALL &&
              n == 2,
          "chunked size query without consuming");
    CHECK(anhttp1_chunked_feed(dec, (const uint8_t *)"5\r\nhe", 5, out,
                               sizeof(out), &n, &rest) == ANHTTP1_MORE &&
              n == 2 && memcmp(out, "he", 2) == 0,
          "chunked feed more");
    CHECK(anhttp1_chunked_feed(dec, (const uint8_t *)"llo\r\n0\r\n\r\n", 12, out,
                               sizeof(out), &n, &rest) == ANHTTP1_OK &&
              n == 3 && memcmp(out, "llo", 3) == 0,
          "chunked feed done");
    anhttp1_chunked_free(dec);
    anhttp1_chunked_free(0);

    anhttp1_result_free(h);
    printf("capi_c_smoke: %d checks PASS\n", checks);
    return 0;
}
