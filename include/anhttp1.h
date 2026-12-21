#ifndef ANHTTP1_H
#define ANHTTP1_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * anhttp1 C ABI
 *
 * Shared library: build/libanhttp1.so (Linux ELF x86-64, System V ABI).
 * Link with -lanhttp1 or load with dlopen(); exported symbols use the
 * anhttp1_ prefix.
 *
 * The parser is a strict RFC 9112 message-head parser (aligned with
 * verilith-http 0.1.0 strict mode). It parses request/response heads only:
 * status, framing fields and the header span table are reported, but body
 * bytes are not consumed or validated. See docs/C_API.md for the full body
 * and integration notes.
 *
 * Ownership and lifetimes:
 *   - anhttp1_parse_request() / anhttp1_parse_response() copy the input bytes
 *     into a private buffer, parse the head, and return an opaque result
 *     handle (> 0). They return 0 only for invalid arguments or allocation
 *     failure. A parse rejection is reported by a result handle whose status
 *     is ANHTTP1_STATUS_ERROR and whose err is one of ANHTTP1_PARSE_ERR_*.
 *   - anhttp1_result_free(result) releases the input copy, the header span
 *     table and the result handle. result <= 0 is a no-op. Using a handle
 *     after freeing it or freeing it twice is undefined behavior.
 *   - Input buffers are not retained after the call returns; the caller may
 *     reuse or free them immediately. Output is written only to caller
 *     buffers (except for the explicit result/chunked handles).
 *   - Each result/decoder handle is a single-threaded object. The underlying
 *     AnLang runtime keeps process-global allocation state without a lock;
 *     synchronize calls externally, or isolate runtimes per thread (for
 *     example with dlmopen(LM_ID_NEWLM, ...) or separate .so copies).
 *
 * Buffer semantics (all copy accessors and chunked decode):
 *   - out_len must be non-NULL and receives the byte length, excluding the
 *     optional trailing NUL.
 *   - out == NULL with cap == 0 is a size query. A non-empty value returns
 *     ANHTTP1_ERR_BUFFER_TOO_SMALL with *out_len set to the required length;
 *     a zero-length value returns ANHTTP1_OK with *out_len = 0.
 *   - out == NULL with cap > 0 is ANHTTP1_ERR_INVALID_ARGUMENT.
 *   - cap < len returns ANHTTP1_ERR_BUFFER_TOO_SMALL with *out_len = len and
 *     leaves out untouched.
 *   - cap >= len writes len bytes. If cap >= len + 1, a trailing NUL is also
 *     written at out[len] (NUL is not included in *out_len).
 *   - Strings/bytes may contain embedded NUL; always trust *out_len.
 *   - For anhttp1_chunked_feed(), a size query (out == NULL) never consumes
 *     the input or advances the decoder state.
 */

typedef int64_t anhttp1_result;
typedef int64_t anhttp1_chunked_decoder;

/* Result return codes and chunked status. */
typedef enum anhttp1_rc {
    ANHTTP1_OK = 0,
    ANHTTP1_MORE = 1,                  /* chunked input incomplete */
    ANHTTP1_ERR_INVALID_ARGUMENT = -1, /* bad handle or argument */
    ANHTTP1_ERR_NO_MEMORY = -2,
    ANHTTP1_ERR_BUFFER_TOO_SMALL = -3,
    ANHTTP1_ERR_CHUNKED = -4,          /* invalid chunked body */
    ANHTTP1_ERR_NO_HEADER = -5         /* header index out of range */
} anhttp1_rc;

/* parse_result.status values. */
typedef enum anhttp1_status {
    ANHTTP1_STATUS_PARTIAL = 0,
    ANHTTP1_STATUS_COMPLETE = 1,
    ANHTTP1_STATUS_ERROR = 2
} anhttp1_status;

/* parse_result.err values (0 = none). */
typedef enum anhttp1_parse_err {
    ANHTTP1_PARSE_ERR_NONE = 0,
    ANHTTP1_PARSE_ERR_METHOD = 1,
    ANHTTP1_PARSE_ERR_TARGET = 2,
    ANHTTP1_PARSE_ERR_VERSION = 3,
    ANHTTP1_PARSE_ERR_STATUS = 4,
    ANHTTP1_PARSE_ERR_NEWLINE = 5,
    ANHTTP1_PARSE_ERR_HEADER_NAME = 6,
    ANHTTP1_PARSE_ERR_HEADER_VALUE = 7,
    ANHTTP1_PARSE_ERR_TOO_MANY_HEADERS = 8,
    ANHTTP1_PARSE_ERR_CONTENT_LENGTH = 9,
    ANHTTP1_PARSE_ERR_TRANSFER_ENCODING = 10,
    ANHTTP1_PARSE_ERR_CONTENT_LENGTH_AND_TRANSFER_ENCODING = 11,
    ANHTTP1_PARSE_ERR_TRANSFER_ENCODING_HTTP10 = 12,
    ANHTTP1_PARSE_ERR_HOST = 13,
    ANHTTP1_PARSE_ERR_CHUNKED = 14
} anhttp1_parse_err;

/* parse_result.body_kind values (RFC 9112 section 6.3). */
typedef enum anhttp1_body_kind {
    ANHTTP1_BODY_EMPTY = 0,
    ANHTTP1_BODY_LENGTH = 1,
    ANHTTP1_BODY_CHUNKED = 2,
    ANHTTP1_BODY_CLOSE = 3
} anhttp1_body_kind;

/*
 * Head-only parse entry points.
 *
 * data is copied internally; data == NULL is valid only when len == 0.
 * max_headers limits the number of field lines (0 is valid: any field line
 * yields ANHTTP1_PARSE_ERR_TOO_MANY_HEADERS).
 *
 * The parser examines only the message head. Completeness covers the head
 * (request/status line, all field lines and the terminating empty line), not
 * the body. If the head is incomplete the result has status PARTIAL; if the
 * head is invalid, status ERROR with err set. On COMPLETE:
 *   - head_len is the byte offset just past the terminating CRLF CRLF;
 *   - body_off equals head_len (body starts immediately after the head);
 *   - body_kind/body_len describe the framing (body_len is the declared
 *     Content-Length for BODY_LENGTH, otherwise 0).
 * The parser does NOT require body bytes to be present, does NOT validate
 * Content-Length body length, and does NOT validate or decode a chunked body.
 * Callers streaming a full HTTP message must accumulate body bytes according
 * to body_kind/body_len and use the chunked decoder for BODY_CHUNKED.
 *
 * head_request complements framing for HEAD responses (no message body);
 * connect_request selects the CONNECT 2xx tunnel rule. Both are false for
 * normal responses.
 *
 * Returns a result handle > 0, or 0 on invalid arguments/allocation failure.
 */
int64_t anhttp1_parse_request(const uint8_t *data, size_t len,
                              uint64_t max_headers);
int64_t anhttp1_parse_response(const uint8_t *data, size_t len,
                               uint64_t max_headers, bool head_request,
                               bool connect_request);

/* Release a result handle. result <= 0 is a no-op. */
void anhttp1_result_free(int64_t result);

/* Scalar accessors. Invalid handles return -1 for signed status/err and 0
 * for unsigned getters. */
int64_t anhttp1_result_status(int64_t result);
int64_t anhttp1_result_err(int64_t result);
uint64_t anhttp1_result_method_off(int64_t result);
uint64_t anhttp1_result_method_len(int64_t result);
uint64_t anhttp1_result_target_off(int64_t result);
uint64_t anhttp1_result_target_len(int64_t result);
uint64_t anhttp1_result_reason_off(int64_t result);
uint64_t anhttp1_result_reason_len(int64_t result);
uint64_t anhttp1_result_minor_version(int64_t result);
uint64_t anhttp1_result_http_status(int64_t result);
uint64_t anhttp1_result_head_len(int64_t result);
uint64_t anhttp1_result_body_off(int64_t result);
uint64_t anhttp1_result_body_kind(int64_t result);
uint64_t anhttp1_result_body_len(int64_t result);
uint64_t anhttp1_result_header_count(int64_t result);

/* Copy method/target/reason spans into caller buffers (see buffer semantics
 * above). Return ANHTTP1_OK, ANHTTP1_ERR_INVALID_ARGUMENT, or
 * ANHTTP1_ERR_BUFFER_TOO_SMALL. */
int64_t anhttp1_result_method(int64_t result, uint8_t *out, size_t cap,
                              size_t *out_len);
int64_t anhttp1_result_target(int64_t result, uint8_t *out, size_t cap,
                              size_t *out_len);
int64_t anhttp1_result_reason(int64_t result, uint8_t *out, size_t cap,
                              size_t *out_len);

/* Copy header field name/value at index idx (0-based, in wire order). OWS
 * around the value is trimmed, matching model.header_value(). Returns
 * ANHTTP1_ERR_NO_HEADER when idx >= header_count. */
int64_t anhttp1_result_header_name(int64_t result, size_t idx, uint8_t *out,
                                   size_t cap, size_t *out_len);
int64_t anhttp1_result_header_value(int64_t result, size_t idx, uint8_t *out,
                                    size_t cap, size_t *out_len);

/* Copy a human-readable error message for code 0..14 ("unknown error" for
 * other values) into out. Uses the buffer semantics above. */
int64_t anhttp1_error_name(int64_t code, uint8_t *out, size_t cap,
                           size_t *out_len);

/*
 * Chunked decoding.
 *
 * One-shot stateless decode of data[0..len):
 *   Returns ANHTTP1_OK when a complete chunked body (including trailers) was
 *   decoded, ANHTTP1_MORE when the input ends inside the chunked body, or a
 *   negative error code. On success *out_len is the decoded body length and
 *   *rest_out (when non-NULL) is the number of unconsumed trailing input
 *   bytes at data + len - *rest_out. On ANHTTP1_MORE the decoded prefix of
 *   complete chunks is returned and *rest_out is 0; callers that need to
 *   continue a split body should use the incremental decoder below.
 *   For incomplete output, partial decoded bytes are still written when cap
 *   is sufficient; otherwise ANHTTP1_ERR_BUFFER_TOO_SMALL reports the
 *   required length. Invalid chunked input returns ANHTTP1_ERR_CHUNKED.
 */
int64_t anhttp1_chunked_decode(const uint8_t *data, size_t len,
                               uint8_t *out, size_t cap, size_t *out_len,
                               size_t *rest_out);

/*
 * Incremental chunked decoder.
 *
 * anhttp1_chunked_new() returns a decoder handle (> 0) or 0 on allocation
 * failure. keep_trailers selects chunked_keeping_trailers() semantics: when
 * true the decoder stops right after the terminating 0-size chunk and leaves
 * the trailer section in rest; when false it validates and consumes trailers
 * and finishes after the final empty line.
 *
 * anhttp1_chunked_feed() feeds one caller chunk and returns ANHTTP1_OK when
 * the body is complete, ANHTTP1_MORE when more input is needed, or a negative
 * error code. Decoded bytes for this feed are written to out/out_len;
 * *rest_out (when non-NULL) is the count of unconsumed trailing bytes at
 * data + len - *rest_out on completion. A size query or too-small cap does
 * not consume the input or advance the decoder state, so the same feed may
 * be retried with a larger buffer. On ANHTTP1_ERR_CHUNKED the decoder state
 * is left unchanged and *out_len is 0.
 */
int64_t anhttp1_chunked_new(bool keep_trailers);
int64_t anhttp1_chunked_feed(int64_t decoder, const uint8_t *data, size_t len,
                             uint8_t *out, size_t cap, size_t *out_len,
                             size_t *rest_out);
void anhttp1_chunked_free(int64_t decoder);

#ifdef __cplusplus
}
#endif

#endif /* ANHTTP1_H */
