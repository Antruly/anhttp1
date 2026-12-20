"""Explicit expected-result vectors ported/adapted from verilith-http's
tests/parse.rs, tests/smuggling.rs, tests/c/native.c, and picohttpparser's
test.c shapes (strict verilith semantics on the deliberate differences).

Kinds:
  ("req", tag, payload, expectation)
  ("chunk", payload, expectation)
  ("chunk_keep", payload, expectation)
Expectations:
  ("C", head_len, body_kind, body_len, header_count)  (body_len 0 unless Length)
  ("P",)
  ("E", err_code)
  ("K", status, out, rest, body_bytes_or_None)
"""

RS = (
    b"GET /wp-content/uploads/2010/03/hello-kitty-darth-vader-pink.jpg HTTP/1.1\r\n"
    b"Host: www.kittyhell.com\r\n"
    b"User-Agent: Mozilla/5.0 (Macintosh; U; Intel Mac OS X 10.6; ja-JP-mac; rv:1.9.2.3) Gecko/20100401 Firefox/3.6.3 Pathtraq/0.9\r\n"
    b"Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8\r\n"
    b"Accept-Language: ja,en-us;q=0.7,en;q=0.3\r\n"
    b"Accept-Encoding: gzip,deflate\r\n"
    b"Accept-Charset: Shift_JIS,utf-8;q=0.7,*;q=0.7\r\n"
    b"Keep-Alive: 115\r\n"
    b"Connection: keep-alive\r\n"
    b"Cookie: wp_ozh_wsa_visits=2; wp_ozh_wsa_visit_lasttime=xxxxxxxxxx; __utma=xxxxxxxxx.xxxxxxxxxx.xxxxxxxxxx.xxxxxxxxxx.xxxxxxxxxx.x; __utmz=xxxxxxxxx.xxxxxxxxxx.x.x.utmccn=(referral)|utmcsr=reader.livedoor.com|utmcct=/reader/|utmcmd=referral\r\n"
    b"\r\n"
)

PICO_REQ = (
    b"GET /hoge HTTP/1.1\r\nHost: example.com\r\nUser-Agent: pico\r\nAccept: */*\r\n\r\n"
)

REQUESTS = [
    # verilith tests/parse.rs
    ("verilith_rs_request", 0, RS, ("C", len(RS), 0, 0, 9)),
    ("verilith_rs_request_trailing", 0, RS + b"GARBAGE\0\0", ("C", len(RS), 0, 0, 9)),
    ("verilith_rs_response", 1, b"HTTP/1.1 404 Not Found\r\nContent-Length: 3\r\n\r\nabc", ("C", 45, 1, 3, 1)),
    ("response_no_space_reason", 1, b"HTTP/1.1 200\r\n\r\n", ("C", 16, 3, 0, 0)),
    # native.c
    ("native_get", 0, b"GET /index.html?x=1 HTTP/1.1\r\nHost: example.com\r\nAccept:  */* \r\nX-Empty:\r\n\r\nBODY", ("C", 76, 0, 0, 3)),
    ("native_ok_response", 1, b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nServer: x\r\n\r\nhello", ("C", 49, 1, 5, 2)),
    ("native_head_response", 2, b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nServer: x\r\n\r\nhello", ("C", 49, 0, 0, 2)),
    ("native_close_response", 1, b"HTTP/1.0 404 \r\n\r\n", ("C", 17, 3, 0, 0)),
    # picohttpparser test.c shapes (strict semantics)
    ("pico_simple_1.0", 0, b"GET / HTTP/1.0\r\n\r\n", ("C", 18, 0, 0, 0)),
    ("pico_headers", 0, PICO_REQ, ("C", len(PICO_REQ), 0, 0, 3)),
    ("pico_partial", 0, b"GET / HTTP/1.0\r\n", ("P",)),
    ("pico_partial_header", 0, b"GET / HTTP/1.1\r\nHost: example.com\r\n", ("P",)),
    ("pico_multiline_rejected", 0, b"GET / HTTP/1.0\r\nfoo: a\r\n b\r\n\r\n", ("E", 6)),
    ("pico_bare_lf_rejected", 0, b"GET / HTTP/1.0\n\n", ("E", 5)),
    ("pico_double_space_rejected", 0, b"GET  / HTTP/1.0\r\n\r\n", ("E", 2)),
    # smuggling.rs
    ("cl_te_1", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 6\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\nG", ("E", 11)),
    ("cl_te_2", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\nContent-Length: 4\r\n\r\n", ("E", 11)),
    ("cl_te_case", 0, b"POST / HTTP/1.1\r\nHost: a\r\ncontent-length: 6\r\nTRANSFER-ENCODING: chunked\r\n\r\n", ("E", 11)),
    ("te_space_colon", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding : chunked\r\n\r\n", ("E", 6)),
    ("te_xchunked", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: xchunked\r\n\r\n", ("E", 10)),
    ("te_chunked_identity", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked, identity\r\n\r\n", ("E", 10)),
    ("te_double_line", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\nTransfer-Encoding: x\r\n\r\n", ("E", 10)),
    ("te_chunked_twice", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked, chunked\r\n\r\n", ("E", 10)),
    ("te_vtab", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding:\x0bchunked\r\n\r\n", ("E", 7)),
    ("te_quoted", 0, b'POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: "chunked"\r\n\r\n', ("E", 10)),
    ("te_param", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked;q=1\r\n\r\n", ("E", 10)),
    ("obs_fold_te", 0, b"POST / HTTP/1.1\r\nHost: a\r\nX: y\r\n Transfer-Encoding: chunked\r\n\r\n", ("E", 6)),
    ("te_colon_next_line", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding\r\n : chunked\r\n\r\n", ("E", 6)),
    ("te_folded_value", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chu\r\n nked\r\n\r\n", ("E", 6)),
    # Underscore lookalikes are ordinary header fields (they are not
    # Content-Length / Transfer-Encoding), matching llhttp.
    ("lookalike_te", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer_Encoding: chunked\r\nContent-Length: 1\r\n\r\nx", ("C", 75, 1, 1, 3)),
    ("lookalike_cl", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent_Length: 1\r\n\r\nx", ("C", 47, 0, 0, 2)),
    ("other_underscore", 0, b"POST / HTTP/1.1\r\nHost: a\r\nX_Y: 1\r\n\r\n", ("C", 36, 0, 0, 2)),
    ("te_http10", 0, b"POST / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n", ("E", 12)),
    ("te_gzip_req", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: gzip\r\n\r\n", ("E", 10)),
    ("te_empty_req", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: \r\n\r\n", ("E", 10)),
    ("te_chunked_ok", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n", ("C", 56, 2, 0, 2)),
    ("te_chunked_upper", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: CHUNKED\r\n\r\n", ("C", 56, 2, 0, 2)),
    ("te_gzip_chunked", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: gzip, chunked\r\n\r\n", ("C", 62, 2, 0, 2)),
    ("te_empty_elements", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding:  , gzip ,, chunked , \r\n\r\n", ("C", 70, 2, 0, 2)),
    # Multiple Transfer-Encoding field lines combine as a comma list
    # (RFC 9110 5.3 / RFC 9112 6.1); chunked is last.
    ("te_two_lines", 0, b"POST / HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n\r\n", ("C", 81, 2, 0, 3)),
    ("cl_zero", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 0\r\n\r\n", ("C", 47, 1, 0, 2)),
    ("cl_42", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 42\r\n\r\n", ("C", 48, 1, 42, 2)),
    ("cl_007", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 007\r\n\r\n", ("C", 49, 1, 7, 2)),
    ("cl_ows", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length:  13  \r\n\r\n", ("C", 51, 1, 13, 2)),
    ("cl_19digits", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 9999999999999999999\r\n\r\n", ("C", 65, 1, 9999999999999999999, 2)),
    ("cl_empty", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: \r\n\r\n", ("E", 9)),
    ("cl_plus", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: +5\r\n\r\n", ("E", 9)),
    ("cl_neg", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: -1\r\n\r\n", ("E", 9)),
    ("cl_space", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5 5\r\n\r\n", ("E", 9)),
    ("cl_comma", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5, 5\r\n\r\n", ("E", 9)),
    ("cl_hex", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 0x10\r\n\r\n", ("E", 9)),
    ("cl_overflow", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 18446744073709551616\r\n\r\n", ("E", 9)),
    ("cl_repeat_eq", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\ncontent-length: 05\r\n\r\n", ("C", 67, 1, 5, 3)),
    ("cl_repeat_ne", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\n", ("E", 9)),
    ("cl_repeat_bad", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nContent-Length: 5\r\nContent-Length: x\r\n\r\n", ("E", 9)),
    ("cl_space_colon", 0, b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length : 5\r\n\r\n", ("E", 6)),
    ("host_ok", 0, b"GET / HTTP/1.1\r\nHost: a\r\n\r\n", ("C", 27, 0, 0, 1)),
    ("host_http10_optional", 0, b"GET / HTTP/1.0\r\n\r\n", ("C", 18, 0, 0, 0)),
    ("host_missing", 0, b"GET / HTTP/1.1\r\n\r\n", ("E", 13)),
    ("host_twice", 0, b"GET / HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n", ("E", 13)),
    ("host_twice_10", 0, b"GET / HTTP/1.0\r\nHost: a\r\nhost: a\r\n\r\n", ("E", 13)),
    ("bare_lf_reqline", 0, b"GET / HTTP/1.1\nHost: a\r\n\r\n", ("E", 5)),
    ("bare_lf_header", 0, b"GET / HTTP/1.1\r\nHost: a\n\r\n", ("E", 5)),
    ("bare_lf_end", 0, b"GET / HTTP/1.1\r\nHost: a\r\n\n", ("E", 5)),
    ("bare_cr_header", 0, b"GET / HTTP/1.1\r\nHost: a\rX: b\r\n\r\n", ("E", 5)),
    ("bare_cr_value", 0, b"GET / HTTP/1.1\r\nHost: a\r\nX: b\rc\r\n\r\n", ("E", 5)),
    ("cr_crlf", 0, b"GET / HTTP/1.1\r\r\nHost: a\r\n\r\n", ("E", 5)),
    ("nul_value", 0, b"GET / HTTP/1.1\r\nHost: a\r\nX: a\0b\r\n\r\n", ("E", 7)),
    ("del_value", 0, b"GET / HTTP/1.1\r\nHost: a\r\nX: a\x7fb\r\n\r\n", ("E", 7)),
    ("nul_target", 0, b"GET /\0 HTTP/1.1\r\nHost: a\r\n\r\n", ("E", 2)),
    ("double_space_target", 0, b"GET  / HTTP/1.1\r\nHost: a\r\n\r\n", ("E", 2)),
    ("space_after_version", 0, b"GET / HTTP/1.1 \r\nHost: a\r\n\r\n", ("E", 3)),
    ("tab_req", 0, b"GET\t/ HTTP/1.1\r\nHost: a\r\n\r\n", ("E", 1)),
    ("http20", 0, b"GET / HTTP/2.0\r\nHost: a\r\n\r\n", ("E", 3)),
    ("lower_http", 0, b"GET / http/1.1\r\nHost: a\r\n\r\n", ("E", 3)),
    ("http110", 0, b"GET / HTTP/1.10\r\nHost: a\r\n\r\n", ("E", 3)),
    ("http09", 0, b"GET /\r\n\r\n", ("E", 2)),
    ("leading_empty_lines", 0, b"\r\n\r\nGET / HTTP/1.1\r\nHost: a\r\n\r\n", ("C", 31, 0, 0, 1)),
    ("leading_bare_lf", 0, b"\nGET / HTTP/1.1\r\nHost: a\r\n\r\n", ("E", 5)),
    ("bad_method", 0, b"GE(T / HTTP/1.1\r\nHost: a\r\n\r\n", ("E", 1)),
    ("space_before_colon", 0, b"GET / HTTP/1.1\r\nHost : a\r\n\r\n", ("E", 6)),
    ("obs_fold", 0, b"GET / HTTP/1.1\r\nHost: a\r\n b\r\n\r\n", ("E", 6)),
    ("del_host_value", 0, b"GET / HTTP/1.1\r\nHost: a\x7f\r\n\r\n", ("E", 7)),
    # responses
    ("resp_cl", 1, b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n", ("C", 38, 1, 5, 1)),
    ("resp_head", 2, b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n", ("C", 38, 0, 0, 1)),
    ("resp_204", 1, b"HTTP/1.1 204 No Content\r\nContent-Length: 5\r\n\r\n", ("C", 46, 0, 0, 1)),
    ("resp_close", 1, b"HTTP/1.1 200 OK\r\n\r\n", ("C", 19, 3, 0, 0)),
    ("resp_te_gzip", 1, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\n", ("C", 44, 3, 0, 1)),
    ("resp_te_chunked", 1, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", ("C", 47, 2, 0, 1)),
    ("resp_cl_te", 1, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n", ("E", 11)),
    ("resp_304_cl_te", 1, b"HTTP/1.1 304 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n", ("E", 11)),
    ("resp_bad_status", 1, b"HTTP/1.1 200X\r\n\r\n", ("E", 4)),
    ("resp_connect_2xx", 3, b"HTTP/1.1 200 Connection established\r\nContent-Length: 5\r\n\r\n", ("C", 58, 0, 0, 1)),
    ("resp_100", 1, b"HTTP/1.1 100 Continue\r\n\r\n", ("C", 25, 0, 0, 0)),
]

CHUNKS = [
    ("basic", b"5\r\nhello\r\n0\r\n\r\n", False, ("K", 1, 5, 0, b"hello")),
    ("ext quoted", b"5;a=b;c=\"d\\\"e\"\r\nhello\r\n0\r\n\r\n", False, ("K", 1, 5, 0, b"hello")),
    ("bws ext", b"5 ; a = b\r\nhello\r\n0\r\nX: y\r\n\r\n", False, ("K", 1, 5, 0, b"hello")),
    ("rest", b"5\r\nhello\r\n0\r\n\r\nNEXT", False, ("K", 1, 5, 4, b"hello")),
    ("more", b"5\r\nhel", False, ("K", 0, 3, 0, None)),
    ("max chunk pending", b"ffffffffffffffff\r\nab", False, ("K", 0, 2, 0, None)),
    ("keep trailers", b"5\r\nhello\r\n0\r\nX-T: 1\r\n\r\nNEXT", True, ("K", 1, 5, 14, b"hello")),
    ("empty", b"0\r\n\r\n", False, ("K", 1, 0, 0, b"")),
]

CHUNK_ERRORS = [
    b"5\nhello\r\n0\r\n\r\n",
    b"5\r\nhello\n0\r\n\r\n",
    b"5\r\nhelloXX0\r\n\r\n",
    b"5;a\nb\r\nhello\r\n0\r\n\r\n",
    b"5;a=\"b\nc\"\r\nhello\r\n0\r\n\r\n",
    b"5;a\rb\r\nhello\r\n0\r\n\r\n",
    b"5 \r\nhello\r\n0\r\n\r\n",
    b"-5\r\nhello\r\n0\r\n\r\n",
    b"0x5\r\nhello\r\n0\r\n\r\n",
    b"+5\r\nhello\r\n0\r\n\r\n",
    b"\r\n5\r\nhello\r\n0\r\n\r\n",
    b"10000000000000000\r\n",
    b"5\r\nhello\r\n0\r\n\n",
    b"5\r\nhello\r\n0\r\nX: y\n\r\n",
    b"5\r\nhello\r\n0\r\nX : y\r\n\r\n",
]
