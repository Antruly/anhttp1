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

    /* Reusable parser context. */
    anhttp1_parser p = anhttp1_parser_new();
    CHECK(p > 0, "parser new");
    CHECK(anhttp1_parser_parse_request(p, (const uint8_t *)req, strlen(req),
                                       100) == ANHTTP1_OK,
          "parser parse request");
    CHECK(anhttp1_parser_status(p) == ANHTTP1_STATUS_COMPLETE &&
              anhttp1_parser_err(p) == ANHTTP1_PARSE_ERR_NONE &&
              anhttp1_parser_method_len(p) == 4 &&
              anhttp1_parser_target_len(p) == 3 &&
              anhttp1_parser_body_kind(p) == ANHTTP1_BODY_LENGTH &&
              anhttp1_parser_body_len(p) == 5 &&
              anhttp1_parser_body_off(p) == anhttp1_parser_head_len(p) &&
              anhttp1_parser_header_count(p) == 3,
          "parser scalars");
    CHECK(anhttp1_parser_method(p, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 4 && memcmp(out, "POST", 4) == 0,
          "parser copy method");
    CHECK(anhttp1_parser_header_value(p, 2, out, sizeof(out), &n) ==
                  ANHTTP1_OK &&
              n == 5 && memcmp(out, "value", 5) == 0 && out[5] == '\0',
          "parser copy header value");
    memset(out, 0xAA, sizeof(out));
    CHECK(anhttp1_parser_header_value(p, 2, out, 5, &n) == ANHTTP1_OK &&
              n == 5 && memcmp(out, "value", 5) == 0 && out[5] == 0xAA,
          "parser exact cap");
    n = 99;
    CHECK(anhttp1_parser_header_value(p, 2, NULL, 0, &n) ==
                  ANHTTP1_ERR_BUFFER_TOO_SMALL &&
              n == 5,
          "parser size query");
    CHECK(anhttp1_parser_header_value(p, 9, out, sizeof(out), &n) ==
                  ANHTTP1_ERR_NO_HEADER &&
              n == 0,
          "parser header out of range");
    /* Reuse with a shorter message; stale fields and headers must clear. */
    static const char req2[] = "GET / HTTP/1.1\r\nHost: b\r\n\r\n";
    CHECK(anhttp1_parser_parse_request(p, (const uint8_t *)req2,
                                       strlen(req2), 100) == ANHTTP1_OK,
          "parser parse second message");
    CHECK(anhttp1_parser_status(p) == ANHTTP1_STATUS_COMPLETE &&
              anhttp1_parser_header_count(p) == 1 &&
              anhttp1_parser_body_kind(p) == ANHTTP1_BODY_EMPTY &&
              anhttp1_parser_body_len(p) == 0 &&
              anhttp1_parser_method_len(p) == 3 &&
              anhttp1_parser_method(p, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 3 && memcmp(out, "GET", 3) == 0,
          "parser reuse");
    CHECK(anhttp1_parser_header_name(p, 1, out, sizeof(out), &n) ==
                  ANHTTP1_ERR_NO_HEADER &&
              n == 0,
          "parser stale header cleared");
    /* Reset, partial, error and response paths. */
    anhttp1_parser_reset(p);
    CHECK(anhttp1_parser_status(p) == ANHTTP1_STATUS_PARTIAL &&
              anhttp1_parser_head_len(p) == 0 &&
              anhttp1_parser_header_count(p) == 0,
          "parser reset");
    CHECK(anhttp1_parser_parse_request(p, (const uint8_t *)"GET / HTTP/1.1\r\n",
                                       16, 100) == ANHTTP1_OK &&
              anhttp1_parser_status(p) == ANHTTP1_STATUS_PARTIAL,
          "parser partial");
    CHECK(anhttp1_parser_parse_request(
              p, (const uint8_t *)"GET / HTTP/1.1\r\n\r\n", 18, 100) ==
                  ANHTTP1_OK &&
              anhttp1_parser_status(p) == ANHTTP1_STATUS_ERROR &&
              anhttp1_parser_err(p) == ANHTTP1_PARSE_ERR_HOST &&
              anhttp1_parser_head_len(p) == 0,
          "parser error result");
    CHECK(anhttp1_parser_parse_response(p, (const uint8_t *)resp, strlen(resp),
                                        100, true, false) == ANHTTP1_OK &&
              anhttp1_parser_status(p) == ANHTTP1_STATUS_COMPLETE &&
              anhttp1_parser_http_status(p) == 200 &&
              anhttp1_parser_body_kind(p) == ANHTTP1_BODY_EMPTY &&
              anhttp1_parser_reason(p, out, sizeof(out), &n) == ANHTTP1_OK &&
              n == 2 && memcmp(out, "OK", 2) == 0,
          "parser HEAD response");
    CHECK(anhttp1_parser_parse_request(p, (const uint8_t *)req, strlen(req),
                                       100) == ANHTTP1_OK &&
              anhttp1_parser_status(p) == ANHTTP1_STATUS_COMPLETE,
          "parser third message");
    CHECK(anhttp1_parser_parse_request(p, NULL, 4, 100) ==
                  ANHTTP1_ERR_INVALID_ARGUMENT &&
              anhttp1_parser_status(p) == ANHTTP1_STATUS_PARTIAL &&
              anhttp1_parser_parse_request(p, NULL, 0, 100) == ANHTTP1_OK &&
              anhttp1_parser_status(p) == ANHTTP1_STATUS_PARTIAL,
          "parser invalid arg clears result");
    CHECK(anhttp1_parser_parse_request(0, (const uint8_t *)req, strlen(req),
                                       100) == ANHTTP1_ERR_INVALID_ARGUMENT &&
              anhttp1_parser_status(0) == -1 &&
              anhttp1_parser_err(-1) == -1 &&
              anhttp1_parser_head_len(0) == 0 &&
              anhttp1_parser_method(0, out, sizeof(out), &n) ==
                  ANHTTP1_ERR_INVALID_ARGUMENT,
          "parser invalid handle sentinels");
    /* Scalar snapshot struct and combined parse+info entry points. */
    anhttp1_result_info info;
    memset(&info, 0, sizeof(info));
    CHECK(anhttp1_parser_parse_request_info(p, (const uint8_t *)req,
                                            strlen(req), 100, &info) ==
                  ANHTTP1_OK &&
              info.status == ANHTTP1_STATUS_COMPLETE &&
              info.err == ANHTTP1_PARSE_ERR_NONE &&
              info.method_len == 4 && info.target_len == 3 &&
              info.body_kind == ANHTTP1_BODY_LENGTH && info.body_len == 5 &&
              info.header_count == 3 && info.head_len > 0 &&
              info.body_off == info.head_len,
          "parser parse_request_info");
    memset(&info, 0xAA, sizeof(info));
    CHECK(anhttp1_parser_parse_response_info(
              p, (const uint8_t *)resp, strlen(resp), 100, true, false,
              &info) == ANHTTP1_OK &&
              info.status == ANHTTP1_STATUS_COMPLETE &&
              info.http_status == 200 &&
              info.body_kind == ANHTTP1_BODY_EMPTY && info.reason_len == 2,
          "parser parse_response_info");
    CHECK(anhttp1_parser_info(p, &info) == ANHTTP1_OK &&
              info.http_status == 200 && info.reason_len == 2,
          "parser info snapshot");
    CHECK(anhttp1_parser_parse_request_info(p, (const uint8_t *)req,
                                            strlen(req), 100, NULL) ==
                  ANHTTP1_ERR_INVALID_ARGUMENT &&
              anhttp1_parser_info(p, NULL) == ANHTTP1_ERR_INVALID_ARGUMENT &&
              anhttp1_parser_info(0, &info) == ANHTTP1_ERR_INVALID_ARGUMENT,
          "parser info invalid args");
    anhttp1_parser_reset(p);
    CHECK(anhttp1_parser_info(p, &info) == ANHTTP1_OK &&
              info.status == ANHTTP1_STATUS_PARTIAL &&
              info.body_off == 0 && info.header_count == 0,
          "parser info after reset");
    anhttp1_parser_reset(0);
    anhttp1_parser_free(0);
    anhttp1_parser_free(p);

    /* Full streaming HTTP/1 parser C ABI. */
    {
        static const char sreq[] =
            "POST /stream HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\nhello";
        anhttp1_stream sp = anhttp1_stream_new(ANHTTP1_STREAM_REQUEST);
        CHECK(sp > 0, "stream new");
        size_t consumed = 0;
        int64_t rc = anhttp1_stream_feed(sp, (const uint8_t *)sreq, strlen(sreq), &consumed);
        CHECK(rc == ANHTTP1_STREAM_OK && consumed == strlen(sreq), "stream feed request");
        anhttp1_event ev;
        int saw_body = 0, saw_hc = 0, saw_mc = 0;
        while (anhttp1_stream_event_next(sp, &ev) == 1) {
            if (ev.type == ANHTTP1_EVT_BODY) {
                saw_body = 1;
                CHECK(ev.len == 5 && ev.data == (const uint8_t *)sreq + strlen(sreq) - 5 &&
                          memcmp(ev.data, "hello", 5) == 0,
                      "stream body borrowed span");
            } else if (ev.type == ANHTTP1_EVT_HEADERS_COMPLETE) {
                saw_hc = 1;
                CHECK(ev.method == ANHTTP1_METHOD_POST &&
                          (ev.flags & ANHTTP1_F_CONTENT_LENGTH) != 0 && ev.aux == 5,
                      "stream headers_complete fields");
                CHECK((unsigned)((ev.aux2 >> 8) & 0xff) == 1 &&
                          (unsigned)(ev.aux2 & 0xff) == 1,
                      "stream headers_complete version aux2");
            } else if (ev.type == ANHTTP1_EVT_MESSAGE_COMPLETE) {
                saw_mc = 1;
            }
        }
        CHECK(saw_body && saw_hc && saw_mc, "stream event sequence");
        CHECK(anhttp1_stream_method(sp) == ANHTTP1_METHOD_POST &&
                  anhttp1_stream_http_major(sp) == 1 &&
                  anhttp1_stream_http_minor(sp) == 1 &&
                  anhttp1_stream_should_keep_alive(sp) == 1 &&
                  anhttp1_stream_message_needs_eof(sp) == 0,
              "stream scalar accessors");
        CHECK(anhttp1_stream_event_next(sp, &ev) == 0, "stream events drained");

        /* Chunked + trailer events and extension spans. */
        anhttp1_stream_reset(sp);
        static const char chreq[] =
            "POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n"
            "4;x=y\r\nabcd\r\n0\r\nX-T: 1\r\n\r\n";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)chreq, strlen(chreq), &consumed);
        CHECK(rc == ANHTTP1_STREAM_OK && consumed == strlen(chreq), "stream chunked feed");
        int saw_ext = 0, saw_trailer = 0, saw_body2 = 0, saw_trailing = 0;
        while (anhttp1_stream_event_next(sp, &ev) == 1) {
            if (ev.type == ANHTTP1_EVT_CHUNK_EXTENSION_NAME && ev.len == 1 &&
                memcmp(ev.data, "x", 1) == 0)
                saw_ext = 1;
            if (ev.type == ANHTTP1_EVT_TRAILER_FIELD && ev.len == 3 &&
                memcmp(ev.data, "X-T", 3) == 0)
                saw_trailer = 1;
            if (ev.type == ANHTTP1_EVT_BODY && ev.len == 4 &&
                memcmp(ev.data, "abcd", 4) == 0)
                saw_body2 = 1;
            if (ev.type == ANHTTP1_EVT_MESSAGE_COMPLETE && (ev.flags & ANHTTP1_F_TRAILING) != 0)
                saw_trailing = 1;
        }
        CHECK(saw_ext && saw_trailer && saw_body2 && saw_trailing,
              "stream chunked/trailer events");
        anhttp1_stream_free(sp);

        /* Upgrade pause, borrowed upgrade bytes, resume_after_upgrade. */
        sp = anhttp1_stream_new(ANHTTP1_STREAM_RESPONSE);
        static const char up[] =
            "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n"
            "Upgrade: websocket\r\n\r\nFRAME";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)up, strlen(up), &consumed);
        CHECK(rc == ANHTTP1_STREAM_PAUSED_UPGRADE &&
                  anhttp1_stream_errno(sp) == ANHTTP1_ERRNO_PAUSED_UPGRADE &&
                  anhttp1_stream_pause_kind(sp) == 2,
              "stream upgrade pause");
        int saw_up = 0;
        while (anhttp1_stream_event_next(sp, &ev) == 1) {
            if (ev.type == ANHTTP1_EVT_UPGRADE) {
                saw_up = 1;
                CHECK(ev.len == 5 && memcmp(ev.data, "FRAME", 5) == 0 && ev.aux == 1,
                      "stream upgrade event borrowed bytes");
            }
        }
        CHECK(saw_up, "stream upgrade event");
        anhttp1_stream_resume_after_upgrade(sp);
        CHECK(anhttp1_stream_errno(sp) == ANHTTP1_ERRNO_OK &&
                  anhttp1_stream_pause_kind(sp) == 0,
              "stream resume_after_upgrade");
        static const char nextresp[] = "HTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\nx";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)nextresp, strlen(nextresp), &consumed);
        CHECK(rc == ANHTTP1_STREAM_OK && consumed == strlen(nextresp),
              "stream next message after upgrade");
        anhttp1_stream_free(sp);

        /* EOF body finish and partial-head finish error. */
        sp = anhttp1_stream_new(ANHTTP1_STREAM_RESPONSE);
        static const char eofm[] = "HTTP/1.0 200 OK\r\n\r\nbody";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)eofm, strlen(eofm), &consumed);
        CHECK(rc == ANHTTP1_STREAM_OK && anhttp1_stream_message_needs_eof(sp) == 1 &&
                  anhttp1_stream_should_keep_alive(sp) == 0,
              "stream EOF response state");
        CHECK(anhttp1_stream_finish(sp) == 0, "stream finish EOF body");
        int saw_end = 0;
        while (anhttp1_stream_event_next(sp, &ev) == 1)
            if (ev.type == ANHTTP1_EVT_MESSAGE_COMPLETE) saw_end = 1;
        CHECK(saw_end, "stream finish message_complete");
        anhttp1_stream_free(sp);
        sp = anhttp1_stream_new(ANHTTP1_STREAM_REQUEST);
        static const char partial[] = "GET / HTTP/1.1\r\nHost: a\r\n";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)partial, strlen(partial), &consumed);
        CHECK(rc == ANHTTP1_STREAM_OK && anhttp1_stream_finish(sp) == ANHTTP1_ERRNO_INVALID_EOF_STATE,
              "stream finish partial returns 14");
        anhttp1_stream_free(sp);

        /* Limits, lenient setter and error metadata copy helpers. */
        sp = anhttp1_stream_new(ANHTTP1_STREAM_REQUEST);
        anhttp1_stream_set_limits(sp, 2, 0, 0, 0);
        anhttp1_stream_set_lenient_mask(sp, ANHTTP1_LENIENT_HEADERS | ANHTTP1_LENIENT_VERSION);
        CHECK(anhttp1_stream_get_lenient_mask(sp) ==
                  (ANHTTP1_LENIENT_HEADERS | ANHTTP1_LENIENT_VERSION),
              "stream lenient mask");
        anhttp1_stream_set_lenient_headers(sp, false);
        CHECK(anhttp1_stream_get_lenient_mask(sp) == ANHTTP1_LENIENT_VERSION,
              "stream lenient setter clear");
        static const char three[] = "GET / HTTP/1.1\r\nHost: a\r\nX: 1\r\nY: 2\r\n\r\n";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)three, strlen(three), &consumed);
        CHECK(rc == ANHTTP1_STREAM_ERROR && anhttp1_stream_errno(sp) == ANHTTP1_ERRNO_LIMIT_HEADERS,
              "stream header count limit 101");
        uint8_t sbuf[64];
        size_t sn = 0;
        CHECK(anhttp1_stream_error_reason(sp, sbuf, sizeof(sbuf), &sn) == 0 &&
                  sn > 0 && memcmp(sbuf, "header count", 12) == 0,
              "stream error reason copy");
        CHECK(anhttp1_stream_errno_name(ANHTTP1_ERRNO_INVALID_HEADER_TOKEN, sbuf,
                                        sizeof(sbuf), &sn) == 0 &&
                  sn == strlen("HPE_INVALID_HEADER_TOKEN") &&
                  memcmp(sbuf, "HPE_INVALID_HEADER_TOKEN", sn) == 0,
              "stream errno name copy");
        CHECK(anhttp1_stream_method_name(ANHTTP1_METHOD_CONNECT, sbuf,
                                         sizeof(sbuf), &sn) == 0 &&
                  sn == 7 && memcmp(sbuf, "CONNECT", 7) == 0,
              "stream method name copy");
        CHECK(anhttp1_stream_errno_name(ANHTTP1_ERRNO_OK, sbuf, 2, &sn) ==
                  ANHTTP1_ERR_BUFFER_TOO_SMALL,
              "stream name copy buffer too small");
        anhttp1_stream_free(sp);
        sp = anhttp1_stream_new(ANHTTP1_STREAM_REQUEST);
        CHECK(sp > 0, "stream new after free");
        anhttp1_stream_free(sp);

        /* Batch borrowed event buffer API. */
        sp = anhttp1_stream_new(ANHTTP1_STREAM_REQUEST);
        static const char bevm[] = "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 4\r\nConnection: keep-alive\r\n\r\nbody";
        rc = anhttp1_stream_feed(sp, (const uint8_t *)bevm, strlen(bevm), &consumed);
        const anhttp1_event *bevs = NULL;
        size_t bevcount = 0;
        CHECK(rc == ANHTTP1_STREAM_OK && consumed == strlen(bevm),
              "stream event_buffer feed");
        CHECK(anhttp1_stream_event_buffer(sp, &bevs, &bevcount) == 0 &&
                  bevs != NULL && bevcount > 0,
              "stream event_buffer returns array");
        int b_saw_body = 0, b_saw_cl = 0, b_saw_mc = 0;
        for (size_t i = 0; i < bevcount; i++) {
            if (bevs[i].type == ANHTTP1_EVT_BODY && bevs[i].len == 4 &&
                bevs[i].data && memcmp(bevs[i].data, "body", 4) == 0)
                b_saw_body = 1;
            if (bevs[i].type == ANHTTP1_EVT_HEADERS_COMPLETE &&
                (bevs[i].flags & ANHTTP1_F_CONTENT_LENGTH) &&
                bevs[i].aux == 4)
                b_saw_cl = 1;
            if (bevs[i].type == ANHTTP1_EVT_MESSAGE_COMPLETE)
                b_saw_mc = 1;
        }
        CHECK(b_saw_body && b_saw_cl && b_saw_mc, "stream event_buffer body/flags/complete");
        CHECK(anhttp1_stream_event_next(sp, &ev) == 0,
              "stream event_next empty after batch drain");
        CHECK(anhttp1_stream_event_buffer(0, &bevs, &bevcount) == -1 &&
                  anhttp1_stream_event_buffer(sp, NULL, &bevcount) == -1,
              "stream event_buffer bad args");
        CHECK(anhttp1_stream_finish(sp) == 0 &&
                  anhttp1_stream_event_buffer(sp, &bevs, &bevcount) == 0 &&
                  bevcount >= 1, "stream event_buffer finish events");
        anhttp1_stream_free(sp);
    }

    anhttp1_result_free(h);
    printf("capi_c_smoke: %d checks PASS\n", checks);
    return 0;
}
