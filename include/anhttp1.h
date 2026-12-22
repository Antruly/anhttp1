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
 * The legacy one-shot/parser API is a strict RFC 9112 message-head parser
 * (aligned with verilith-http 0.1.0 strict mode): it parses request/response
 * heads only (status, framing fields and the header span table), without
 * consuming or validating body bytes. The full streaming parser
 * (anhttp1_stream_*, below) parses complete messages, bodies, chunked
 * data/extensions/trailers, pipelining, Upgrade/CONNECT/WebSocket and all
 * eleven llhttp 9.5.0 LENIENT_* flags. See docs/C_API.md for both APIs.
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
typedef int64_t anhttp1_parser;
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
 * Reusable parser context (lower-overhead bounded-allocation API).
 *
 * anhttp1_parser_new() returns a parser handle (> 0) or 0 on allocation
 * failure. The context owns one reusable input byte buffer and one reusable
 * header span table. Each parse copies the bytes needed for the head into
 * that buffer and overwrites the stored result in place; in steady state no
 * allocation happens per message. Because the parser is head-only, trailing
 * body bytes after a complete head are not copied (all result offsets and
 * header spans still refer to offsets in the original input, and every byte
 * they address is held in the context's private copy). The caller's buffer is
 * never retained and may be reused or freed immediately. anhttp1_parser_free()
 * releases the context and its buffers; parser <= 0 is a no-op.
 *
 * anhttp1_parser_parse_request() / _parse_response() return ANHTTP1_OK (0)
 * when the head was parsed (the result may still be PARTIAL or ERROR; inspect
 * anhttp1_parser_status()/err()), ANHTTP1_ERR_INVALID_ARGUMENT (-1) for a bad
 * handle/pointer/too-long input, or ANHTTP1_ERR_NO_MEMORY (-2) if the reusable
 * input buffer could not grow. On a negative return the stored result is
 * cleared.
 *
 * Lifetime: scalar/header accessors reflect the most recent parse and remain
 * valid until the next parse, anhttp1_parser_reset() or _free() on the same
 * context. As with one-shot results, input buffers are copied and never
 * retained after the call returns; offsets are relative to the copied input
 * (offset 0 is the data pointer passed to parse). anhttp1_parser_reset()
 * clears the stored result while keeping the allocated buffers.
 *
 * Scalar accessors return -1 (signed status/err) or 0 (unsigned getters) for
 * parser <= 0. Copy accessors use the same buffer semantics as the result
 * copy accessors below; header_name/value return ANHTTP1_ERR_NO_HEADER when
 * idx >= header_count.
 */
/* Scalar result snapshot matching the order of the context fields. */
typedef struct anhttp1_result_info {
    int64_t status;
    int64_t err;
    uint64_t method_off;
    uint64_t method_len;
    uint64_t target_off;
    uint64_t target_len;
    uint64_t reason_off;
    uint64_t reason_len;
    uint64_t minor_version;
    uint64_t http_status;
    uint64_t head_len;
    uint64_t body_kind;
    uint64_t body_len;
    uint64_t header_count;
    uint64_t body_off;
} anhttp1_result_info;

anhttp1_parser anhttp1_parser_new(void);
void anhttp1_parser_free(anhttp1_parser parser);
void anhttp1_parser_reset(anhttp1_parser parser);

int64_t anhttp1_parser_parse_request(anhttp1_parser parser,
                                     const uint8_t *data, size_t len,
                                     uint64_t max_headers);
int64_t anhttp1_parser_parse_response(anhttp1_parser parser,
                                      const uint8_t *data, size_t len,
                                      uint64_t max_headers,
                                      bool head_request, bool connect_request);

/* Fill a caller-provided scalar snapshot from the most recent parse.
 * parse_request_info/parse_response_info combine the parse and the snapshot
 * copy in one call; they use the same return codes as parse_request/response
 * and leave *out untouched on a negative return. */
int64_t anhttp1_parser_info(anhttp1_parser parser, anhttp1_result_info *out);
int64_t anhttp1_parser_parse_request_info(anhttp1_parser parser,
                                          const uint8_t *data, size_t len,
                                          uint64_t max_headers,
                                          anhttp1_result_info *out);
int64_t anhttp1_parser_parse_response_info(anhttp1_parser parser,
                                           const uint8_t *data, size_t len,
                                           uint64_t max_headers,
                                           bool head_request, bool connect_request,
                                           anhttp1_result_info *out);

int64_t anhttp1_parser_status(anhttp1_parser parser);
int64_t anhttp1_parser_err(anhttp1_parser parser);
uint64_t anhttp1_parser_method_off(anhttp1_parser parser);
uint64_t anhttp1_parser_method_len(anhttp1_parser parser);
uint64_t anhttp1_parser_target_off(anhttp1_parser parser);
uint64_t anhttp1_parser_target_len(anhttp1_parser parser);
uint64_t anhttp1_parser_reason_off(anhttp1_parser parser);
uint64_t anhttp1_parser_reason_len(anhttp1_parser parser);
uint64_t anhttp1_parser_minor_version(anhttp1_parser parser);
uint64_t anhttp1_parser_http_status(anhttp1_parser parser);
uint64_t anhttp1_parser_head_len(anhttp1_parser parser);
uint64_t anhttp1_parser_body_off(anhttp1_parser parser);
uint64_t anhttp1_parser_body_kind(anhttp1_parser parser);
uint64_t anhttp1_parser_body_len(anhttp1_parser parser);
uint64_t anhttp1_parser_header_count(anhttp1_parser parser);

int64_t anhttp1_parser_method(anhttp1_parser parser, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp1_parser_target(anhttp1_parser parser, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp1_parser_reason(anhttp1_parser parser, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp1_parser_header_name(anhttp1_parser parser, size_t idx,
                                   uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp1_parser_header_value(anhttp1_parser parser, size_t idx,
                                    uint8_t *out, size_t cap, size_t *out_len);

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


/*
 * Full streaming HTTP/1 message parser (llhttp 9.5.0-compatible semantics,
 * including all 11 LENIENT_* flags).  The parser consumes one message (or a
 * pipelined stream of messages) across arbitrary feed boundaries and reports
 * events through a poll queue (anhttp1_stream_event_next).
 *
 * Body, chunk extension and upgrade event data pointers are borrowed directly
 * from the buffer passed to anhttp1_stream_feed(): they are valid only while
 * that caller buffer remains unchanged and alive.  Header, method, URL,
 * status, trailer and start-line event pointers are borrowed from the
 * parser's internal arena and remain valid until the next
 * anhttp1_stream_feed(), anhttp1_stream_reset() or anhttp1_stream_free().
 * Events are discarded at the start of each new feed; drain the queue after
 * every feed before feeding more bytes.
 */

typedef int64_t anhttp1_stream;

typedef enum anhttp1_type {
    ANHTTP1_STREAM_BOTH = 0,
    ANHTTP1_STREAM_REQUEST = 1,
    ANHTTP1_STREAM_RESPONSE = 2
} anhttp1_type;

typedef enum anhttp1_stream_status {
    ANHTTP1_STREAM_OK = 0,
    ANHTTP1_STREAM_PAUSED = 1,
    ANHTTP1_STREAM_PAUSED_UPGRADE = 2,
    ANHTTP1_STREAM_PAUSED_H2_UPGRADE = 3,
    ANHTTP1_STREAM_ERROR = 4
} anhttp1_stream_status;

/* llhttp-compatible errno values plus anhttp1 limit errors >= 100. */
typedef enum anhttp1_errno {
    ANHTTP1_ERRNO_OK = 0,
    ANHTTP1_ERRNO_INTERNAL = 1,
    ANHTTP1_ERRNO_STRICT = 2,
    ANHTTP1_ERRNO_LF_EXPECTED = 3,
    ANHTTP1_ERRNO_UNEXPECTED_CONTENT_LENGTH = 4,
    ANHTTP1_ERRNO_CLOSED_CONNECTION = 5,
    ANHTTP1_ERRNO_INVALID_METHOD = 6,
    ANHTTP1_ERRNO_INVALID_URL = 7,
    ANHTTP1_ERRNO_INVALID_CONSTANT = 8,
    ANHTTP1_ERRNO_INVALID_VERSION = 9,
    ANHTTP1_ERRNO_INVALID_HEADER_TOKEN = 10,
    ANHTTP1_ERRNO_INVALID_CONTENT_LENGTH = 11,
    ANHTTP1_ERRNO_INVALID_CHUNK_SIZE = 12,
    ANHTTP1_ERRNO_INVALID_STATUS = 13,
    ANHTTP1_ERRNO_INVALID_EOF_STATE = 14,
    ANHTTP1_ERRNO_INVALID_TRANSFER_ENCODING = 15,
    ANHTTP1_ERRNO_CB_MESSAGE_BEGIN = 16,
    ANHTTP1_ERRNO_CB_HEADERS_COMPLETE = 17,
    ANHTTP1_ERRNO_CB_MESSAGE_COMPLETE = 18,
    ANHTTP1_ERRNO_CB_CHUNK_HEADER = 19,
    ANHTTP1_ERRNO_CB_CHUNK_COMPLETE = 20,
    ANHTTP1_ERRNO_PAUSED = 21,
    ANHTTP1_ERRNO_PAUSED_UPGRADE = 22,
    ANHTTP1_ERRNO_PAUSED_H2_UPGRADE = 23,
    ANHTTP1_ERRNO_USER = 24,
    ANHTTP1_ERRNO_CR_EXPECTED = 25,
    ANHTTP1_ERRNO_CB_URL_COMPLETE = 26,
    ANHTTP1_ERRNO_CB_STATUS_COMPLETE = 27,
    ANHTTP1_ERRNO_CB_HEADER_FIELD_COMPLETE = 28,
    ANHTTP1_ERRNO_CB_HEADER_VALUE_COMPLETE = 29,
    ANHTTP1_ERRNO_UNEXPECTED_SPACE = 30,
    ANHTTP1_ERRNO_CB_RESET = 31,
    ANHTTP1_ERRNO_CB_METHOD_COMPLETE = 32,
    ANHTTP1_ERRNO_CB_VERSION_COMPLETE = 33,
    ANHTTP1_ERRNO_CB_CHUNK_EXTENSION_NAME_COMPLETE = 34,
    ANHTTP1_ERRNO_CB_CHUNK_EXTENSION_VALUE_COMPLETE = 35,
    ANHTTP1_ERRNO_CB_PROTOCOL_COMPLETE = 38,
    ANHTTP1_ERRNO_LIMIT_HEADER_BYTES = 100,
    ANHTTP1_ERRNO_LIMIT_HEADERS = 101,
    ANHTTP1_ERRNO_LIMIT_LINE = 102,
    ANHTTP1_ERRNO_LIMIT_BODY = 103
} anhttp1_errno;

typedef enum anhttp1_flags {
    ANHTTP1_F_CONNECTION_KEEP_ALIVE = 0x1,
    ANHTTP1_F_CONNECTION_CLOSE = 0x2,
    ANHTTP1_F_CONNECTION_UPGRADE = 0x4,
    ANHTTP1_F_CHUNKED = 0x8,
    ANHTTP1_F_UPGRADE = 0x10,
    ANHTTP1_F_CONTENT_LENGTH = 0x20,
    ANHTTP1_F_SKIPBODY = 0x40,
    ANHTTP1_F_TRAILING = 0x80,
    ANHTTP1_F_TRANSFER_ENCODING = 0x200
} anhttp1_flags;

typedef enum anhttp1_lenient_flags {
    ANHTTP1_LENIENT_HEADERS = 0x1,
    ANHTTP1_LENIENT_CHUNKED_LENGTH = 0x2,
    ANHTTP1_LENIENT_KEEP_ALIVE = 0x4,
    ANHTTP1_LENIENT_TRANSFER_ENCODING = 0x8,
    ANHTTP1_LENIENT_VERSION = 0x10,
    ANHTTP1_LENIENT_DATA_AFTER_CLOSE = 0x20,
    ANHTTP1_LENIENT_OPTIONAL_LF_AFTER_CR = 0x40,
    ANHTTP1_LENIENT_OPTIONAL_CRLF_AFTER_CHUNK = 0x80,
    ANHTTP1_LENIENT_OPTIONAL_CR_BEFORE_LF = 0x100,
    ANHTTP1_LENIENT_SPACES_AFTER_CHUNK_SIZE = 0x200,
    ANHTTP1_LENIENT_HEADER_VALUE_RELAXED = 0x400
} anhttp1_lenient_flags;

typedef enum anhttp1_method {
    ANHTTP1_METHOD_DELETE = 0, ANHTTP1_METHOD_GET = 1, ANHTTP1_METHOD_HEAD = 2,
    ANHTTP1_METHOD_POST = 3, ANHTTP1_METHOD_PUT = 4, ANHTTP1_METHOD_CONNECT = 5,
    ANHTTP1_METHOD_OPTIONS = 6, ANHTTP1_METHOD_TRACE = 7, ANHTTP1_METHOD_COPY = 8,
    ANHTTP1_METHOD_LOCK = 9, ANHTTP1_METHOD_MKCOL = 10, ANHTTP1_METHOD_MOVE = 11,
    ANHTTP1_METHOD_PROPFIND = 12, ANHTTP1_METHOD_PROPPATCH = 13,
    ANHTTP1_METHOD_SEARCH = 14, ANHTTP1_METHOD_UNLOCK = 15, ANHTTP1_METHOD_BIND = 16,
    ANHTTP1_METHOD_REBIND = 17, ANHTTP1_METHOD_UNBIND = 18, ANHTTP1_METHOD_ACL = 19,
    ANHTTP1_METHOD_REPORT = 20, ANHTTP1_METHOD_MKACTIVITY = 21,
    ANHTTP1_METHOD_CHECKOUT = 22, ANHTTP1_METHOD_MERGE = 23,
    ANHTTP1_METHOD_MSEARCH = 24, ANHTTP1_METHOD_NOTIFY = 25,
    ANHTTP1_METHOD_SUBSCRIBE = 26, ANHTTP1_METHOD_UNSUBSCRIBE = 27,
    ANHTTP1_METHOD_PATCH = 28, ANHTTP1_METHOD_PURGE = 29,
    ANHTTP1_METHOD_MKCALENDAR = 30, ANHTTP1_METHOD_LINK = 31,
    ANHTTP1_METHOD_UNLINK = 32, ANHTTP1_METHOD_SOURCE = 33, ANHTTP1_METHOD_PRI = 34,
    ANHTTP1_METHOD_DESCRIBE = 35, ANHTTP1_METHOD_ANNOUNCE = 36,
    ANHTTP1_METHOD_SETUP = 37, ANHTTP1_METHOD_PLAY = 38, ANHTTP1_METHOD_PAUSE = 39,
    ANHTTP1_METHOD_TEARDOWN = 40, ANHTTP1_METHOD_GET_PARAMETER = 41,
    ANHTTP1_METHOD_SET_PARAMETER = 42, ANHTTP1_METHOD_REDIRECT = 43,
    ANHTTP1_METHOD_RECORD = 44, ANHTTP1_METHOD_FLUSH = 45, ANHTTP1_METHOD_QUERY = 46
} anhttp1_method;

typedef enum anhttp1_event_type {
    ANHTTP1_EVT_MESSAGE_BEGIN = 1,
    ANHTTP1_EVT_METHOD = 2,
    ANHTTP1_EVT_URL = 3,
    ANHTTP1_EVT_STATUS = 4,
    ANHTTP1_EVT_PROTOCOL = 5,
    ANHTTP1_EVT_VERSION = 6,
    ANHTTP1_EVT_HEADER_FIELD = 7,
    ANHTTP1_EVT_HEADER_VALUE = 8,
    ANHTTP1_EVT_HEADER_FIELD_COMPLETE = 9,
    ANHTTP1_EVT_HEADER_VALUE_COMPLETE = 10,
    ANHTTP1_EVT_HEADERS_COMPLETE = 11,
    ANHTTP1_EVT_BODY = 12,
    ANHTTP1_EVT_BODY_END = 13,
    ANHTTP1_EVT_CHUNK_HEADER = 14,
    ANHTTP1_EVT_CHUNK_COMPLETE = 15,
    ANHTTP1_EVT_CHUNK_EXTENSION_NAME = 16,
    ANHTTP1_EVT_CHUNK_EXTENSION_NAME_COMPLETE = 17,
    ANHTTP1_EVT_CHUNK_EXTENSION_VALUE = 18,
    ANHTTP1_EVT_CHUNK_EXTENSION_VALUE_COMPLETE = 19,
    ANHTTP1_EVT_TRAILER_FIELD = 20,
    ANHTTP1_EVT_TRAILER_VALUE = 21,
    ANHTTP1_EVT_MESSAGE_COMPLETE = 22,
    ANHTTP1_EVT_UPGRADE = 23,
    ANHTTP1_EVT_FINISH = 24,
    ANHTTP1_EVT_ERROR = 25,
    ANHTTP1_EVT_PAUSED = 26,
    ANHTTP1_EVT_RESUMED = 27,
    ANHTTP1_EVT_RESET = 28,
    ANHTTP1_EVT_PROTOCOL_COMPLETE = 29,
    ANHTTP1_EVT_URL_COMPLETE = 30,
    ANHTTP1_EVT_METHOD_COMPLETE = 31,
    ANHTTP1_EVT_VERSION_COMPLETE = 32,
    ANHTTP1_EVT_STATUS_COMPLETE = 33
} anhttp1_event_type;

typedef struct anhttp1_event {
    uint64_t type;
    uint32_t flags;
    uint32_t method;
    const uint8_t *data;
    size_t len;
    uint64_t aux;
    uint64_t aux2;
} anhttp1_event;

anhttp1_stream anhttp1_stream_new(uint64_t type);
void anhttp1_stream_free(anhttp1_stream parser);
void anhttp1_stream_reset(anhttp1_stream parser);
void anhttp1_stream_set_lenient_mask(anhttp1_stream parser, uint64_t mask);
uint64_t anhttp1_stream_get_lenient_mask(anhttp1_stream parser);
void anhttp1_stream_set_lenient_headers(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_chunked_length(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_keep_alive(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_transfer_encoding(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_version(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_data_after_close(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_optional_lf_after_cr(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_optional_crlf_after_chunk(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_optional_cr_before_lf(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_spaces_after_chunk_size(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_lenient_header_value_relaxed(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_limits(anhttp1_stream parser, uint64_t max_headers,
                               uint64_t max_header_bytes, uint64_t max_line_bytes,
                               uint64_t max_body_bytes);
void anhttp1_stream_set_skip_body(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_connect_request(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_allow_extension_methods(anhttp1_stream parser, bool enabled);
void anhttp1_stream_set_method(anhttp1_stream parser, uint64_t method);

int64_t anhttp1_stream_feed(anhttp1_stream parser, const uint8_t *data,
                            size_t len, size_t *consumed);
int64_t anhttp1_stream_finish(anhttp1_stream parser);
void anhttp1_stream_pause(anhttp1_stream parser);
void anhttp1_stream_resume(anhttp1_stream parser);
void anhttp1_stream_resume_after_upgrade(anhttp1_stream parser);

int64_t anhttp1_stream_errno(anhttp1_stream parser);
uint64_t anhttp1_stream_error_pos(anhttp1_stream parser);
uint64_t anhttp1_stream_error_pos_feed(anhttp1_stream parser);
uint64_t anhttp1_stream_error_stage(anhttp1_stream parser);
uint64_t anhttp1_stream_phase(anhttp1_stream parser);
uint64_t anhttp1_stream_pause_kind(anhttp1_stream parser);
uint64_t anhttp1_stream_type(anhttp1_stream parser);
uint64_t anhttp1_stream_http_major(anhttp1_stream parser);
uint64_t anhttp1_stream_http_minor(anhttp1_stream parser);
uint64_t anhttp1_stream_method(anhttp1_stream parser);
uint64_t anhttp1_stream_http_status(anhttp1_stream parser);
uint64_t anhttp1_stream_upgrade(anhttp1_stream parser);
uint64_t anhttp1_stream_flags(anhttp1_stream parser);
uint64_t anhttp1_stream_content_length(anhttp1_stream parser);
uint64_t anhttp1_stream_should_keep_alive(anhttp1_stream parser);
uint64_t anhttp1_stream_message_needs_eof(anhttp1_stream parser);
uint64_t anhttp1_stream_event_count(anhttp1_stream parser);
uint64_t anhttp1_stream_event_cursor(anhttp1_stream parser);
int64_t anhttp1_stream_event_next(anhttp1_stream parser, anhttp1_event *out);
/*
 * Batch/borrowed event view. Resolves all unread queued events in place,
 * advances the event cursor past them and writes the pointer to the first
 * unread event and the number of unread events. The array and every data
 * pointer in it are borrowed and remain valid until the next
 * anhttp1_stream_feed(), _reset() or _free(). Returns ANHTTP1_OK (0) or -1
 * for a bad handle/argument. After a successful call event_next returns 0
 * until the next feed/finish appends events.
 */
int64_t anhttp1_stream_event_buffer(anhttp1_stream parser,
                                    const anhttp1_event **out_events,
                                    size_t *out_count);

/*
 * Direct / borrowed streaming API (lowest-overhead path, llhttp-parity event
 * stream).
 *
 * anhttp1_stream_new_direct() creates a parser whose feed/finish entries are
 * anhttp1_stream_feed_direct() / anhttp1_stream_finish_direct(). They parse
 * and return the call's events in one step without a separate
 * anhttp1_stream_event_buffer() poll. Event data pointers for start-line
 * tokens, header fields/values and trailer tokens may borrow the data buffer
 * passed to anhttp1_stream_feed_direct() (as body/chunk event pointers
 * already do); they remain valid until the next feed_direct(),
 * finish_direct(), reset() or free() on the same parser and while that input
 * buffer remains unchanged and alive. Tokens split across feeds or produced
 * by the general state machine may point into the parser's internal arena
 * with the same lifetime.
 *
 * The direct event stream contains the events corresponding to the llhttp
 * 9.5.0 callbacks: MESSAGE_BEGIN, METHOD/URL/STATUS/PROTOCOL/VERSION and
 * their *_COMPLETE events, HEADER_FIELD/HEADER_VALUE and *_COMPLETE,
 * HEADERS_COMPLETE, BODY, CHUNK_HEADER, CHUNK_COMPLETE, chunk-extension and
 * trailer events, and MESSAGE_COMPLETE. Synthetic bookkeeping events
 * (RESET, BODY_END, UPGRADE, FINISH, ERROR, PAUSED, RESUMED) are not emitted;
 * the feed/finish return value, errno and scalar accessors report them.
 * The returned event array is borrowed from the parser and remains valid
 * until the next feed_direct(), finish_direct(), reset() or free().
 * *out_events receives the first event, *out_count the event count (0 is
 * valid). feed_direct() returns the stream status (0..4) or -1 on invalid
 * arguments; finish_direct() returns the finish status (0 or 14) or -1.
 */
anhttp1_stream anhttp1_stream_new_direct(uint64_t type);
int64_t anhttp1_stream_feed_direct(anhttp1_stream parser, const uint8_t *data,
                                   size_t len, size_t *consumed,
                                   const anhttp1_event **out_events,
                                   size_t *out_count);
int64_t anhttp1_stream_finish_direct(anhttp1_stream parser,
                                     const anhttp1_event **out_events,
                                     size_t *out_count);

int64_t anhttp1_stream_error_reason(anhttp1_stream parser, uint8_t *out,
                                    size_t cap, size_t *out_len);
int64_t anhttp1_stream_errno_name(int64_t errno_code, uint8_t *out,
                                  size_t cap, size_t *out_len);
int64_t anhttp1_stream_method_name(uint64_t method, uint8_t *out,
                                   size_t cap, size_t *out_len);

#ifdef __cplusplus
}
#endif

#endif /* ANHTTP1_H */
