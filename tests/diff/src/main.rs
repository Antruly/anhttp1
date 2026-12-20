use std::io::{self, Read, Write};
use verilith_http::{parse_request_with, parse_response, Body, Chunked, ChunkedDecoder, Error, Status};

fn err_code(e: Error) -> i64 {
    match e {
        Error::Method => 1,
        Error::Target => 2,
        Error::Version => 3,
        Error::Status => 4,
        Error::NewLine => 5,
        Error::HeaderName => 6,
        Error::HeaderValue => 7,
        Error::TooManyHeaders => 8,
        Error::ContentLength => 9,
        Error::TransferEncoding => 10,
        Error::ContentLengthAndTransferEncoding => 11,
        Error::TransferEncodingHttp10 => 12,
        Error::Host => 13,
        Error::Chunked => 14,
        _ => 99,
    }
}

fn fnv_bytes(b: &[u8]) -> u64 {
    let mut h: u64 = 14695981039346656037;
    for &c in b {
        h = (h ^ (c as u64)).wrapping_mul(1099511628211);
    }
    h
}

fn fnv_headers(buf: &[u8], hs: &[verilith_http::Header]) -> u64 {
    let mut h: u64 = 14695981039346656037;
    for hd in hs {
        for &c in &buf[hd.name.start..hd.name.end] {
            h = (h ^ (c as u64)).wrapping_mul(1099511628211);
        }
        h = (h ^ 31u64).wrapping_mul(1099511628211);
        for &c in &buf[hd.value.start..hd.value.end] {
            h = (h ^ (c as u64)).wrapping_mul(1099511628211);
        }
        h = (h ^ 30u64).wrapping_mul(1099511628211);
    }
    h
}

fn body_kind(b: Body) -> (u64, u64) {
    match b {
        Body::Empty => (0, 0),
        Body::Length(n) => (1, n),
        Body::Chunked => (2, 0),
        Body::Close => (3, 0),
    }
}

fn sha256_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2,
    ];
    let mut msg = data.to_vec();
    let bitlen = (msg.len() as u64) * 8;
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bitlen.to_be_bytes());
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[4*i], chunk[4*i+1], chunk[4*i+2], chunk[4*i+3]]);
        }
        for i in 16..64 {
            let s0 = w[i-15].rotate_right(7) ^ w[i-15].rotate_right(18) ^ (w[i-15] >> 3);
            let s1 = w[i-2].rotate_right(17) ^ w[i-2].rotate_right(19) ^ (w[i-2] >> 10);
            w[i] = w[i-16].wrapping_add(s0).wrapping_add(w[i-7]).wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g; g = f; f = e; e = d.wrapping_add(t1);
            d = c; c = b; b = a; a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut out = String::with_capacity(64);
    for v in h {
        out.push_str(&format!("{:08x}", v));
    }
    out
}

fn emit_parse(buf: &[u8], headers: &[verilith_http::Header], st: &str, err: i64,
              head_len: usize, body: Body, fields: (Option<(usize, usize)>, Option<(usize, usize)>, Option<(usize, usize)>, u64, u64)) {
    let (m, t, r, code, minor) = fields;
    if st != "C" {
        println!("P status={} err={} head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 code=0 minor=0 hh=0", st, err);
        return;
    }
    let (mo, ml) = m.unwrap_or((0, 0));
    let (to, tl) = t.unwrap_or((0, 0));
    let (ro, rl) = r.unwrap_or((0, 0));
    let mh = fnv_bytes(&buf[mo..mo + ml]);
    let th = fnv_bytes(&buf[to..to + tl]);
    let rh = fnv_bytes(&buf[ro..ro + rl]);
    let (bk, bl) = body_kind(body);
    let hh = fnv_headers(buf, headers);
    println!("P status=C err=0 head={} body={}:{} nh={} m={}:{:x} t={}:{:x} r={}:{:x} code={} minor={} hh={:x}",
        head_len, bk, bl, headers.len(), ml, mh, tl, th, rl, rh, code, minor, hh);
}

fn handle_parse(tag: u8, payload: &[u8], out: &mut dyn Write) {
    let mut hs: Vec<verilith_http::Header> = Vec::new();
    let mut line = String::new();
    let emit = |line: &mut String, buf: &[u8], hs: &[verilith_http::Header], st: &str, err: i64,
                head_len: usize, body: Body, fields: (Option<(usize, usize)>, Option<(usize, usize)>, Option<(usize, usize)>, u64, u64)| {
        let (m, t, r, code, minor) = fields;
        if st != "C" {
            line.push_str(&format!("P status={} err={} head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 code=0 minor=0 hh=0\n", st, err));
            return;
        }
        let (mo, ml) = m.unwrap_or((0, 0));
        let (to, tl) = t.unwrap_or((0, 0));
        let (ro, rl) = r.unwrap_or((0, 0));
        let mh = fnv_bytes(&buf[mo..mo + ml]);
        let th = fnv_bytes(&buf[to..to + tl]);
        let rh = fnv_bytes(&buf[ro..ro + rl]);
        let (bk, bl) = body_kind(body);
        let hh = fnv_headers(buf, hs);
        line.push_str(&format!("P status=C err=0 head={} body={}:{} nh={} m={}:{:x} t={}:{:x} r={}:{:x} code={} minor={} hh={:x}\n",
            head_len, bk, bl, hs.len(), ml, mh, tl, th, rl, rh, code, minor, hh));
    };
    if tag == 0 {
        match parse_request_with(payload, 0, 100, &mut hs) {
            Ok(Status::Complete(req)) => emit(&mut line, payload, &hs, "C", 0, req.head_len, req.body,
                (Some((req.method().as_ptr() as usize - payload.as_ptr() as usize, req.method().len())),
                 Some((req.target().as_ptr() as usize - payload.as_ptr() as usize, req.target().len())),
                 None, 0, req.minor_version() as u64)),
            Ok(Status::Partial) => emit(&mut line, payload, &hs, "P", 0, 0, Body::Empty, (None, None, None, 0, 0)),
            Err(e) => emit(&mut line, payload, &hs, "E", err_code(e), 0, Body::Empty, (None, None, None, 0, 0)),
        }
    } else if tag == 1 || tag == 2 || tag == 3 {
        let (head, connect) = (tag == 2, tag == 3);
        match parse_response(payload, head, connect, &mut hs) {
            Ok(Status::Complete(resp)) => emit(&mut line, payload, &hs, "C", 0, resp.head_len, resp.body,
                (None, None,
                 Some((resp.reason().as_ptr() as usize - payload.as_ptr() as usize, resp.reason().len())),
                 resp.status() as u64, resp.minor_version() as u64)),
            Ok(Status::Partial) => emit(&mut line, payload, &hs, "P", 0, 0, Body::Empty, (None, None, None, 0, 0)),
            Err(e) => emit(&mut line, payload, &hs, "E", err_code(e), 0, Body::Empty, (None, None, None, 0, 0)),
        }
    } else if tag == 4 {
        let last_len = u32::from_le_bytes([payload[0], payload[1], payload[2], payload[3]]) as usize;
        let max_headers = u32::from_le_bytes([payload[4], payload[5], payload[6], payload[7]]) as usize;
        let sub = &payload[8..];
        match parse_request_with(sub, last_len, max_headers, &mut hs) {
            Ok(Status::Complete(req)) => emit(&mut line, sub, &hs, "C", 0, req.head_len, req.body,
                (Some((req.method().as_ptr() as usize - sub.as_ptr() as usize, req.method().len())),
                 Some((req.target().as_ptr() as usize - sub.as_ptr() as usize, req.target().len())),
                 None, 0, req.minor_version() as u64)),
            Ok(Status::Partial) => emit(&mut line, sub, &hs, "P", 0, 0, Body::Empty, (None, None, None, 0, 0)),
            Err(e) => emit(&mut line, sub, &hs, "E", err_code(e), 0, Body::Empty, (None, None, None, 0, 0)),
        }
    }
    out.write_all(line.as_bytes()).unwrap();
}

fn handle_chunked_one(payload: &[u8], keep: bool, out: &mut dyn Write) {
    let mut buf = payload.to_vec();
    let mut d = if keep { ChunkedDecoder::keeping_trailers() } else { ChunkedDecoder::new() };
    let res = d.decode(&mut buf);
    let ind = d.in_data();
    match res {
        Ok(Chunked::More { out: n }) => {
            writeln!(out, "K status=more out={} rest=0 sha={} in_data={}", n, sha256_hex(&buf[..n]), ind as u8).unwrap();
        }
        Ok(Chunked::Done { out: n, rest }) => {
            writeln!(out, "K status=done out={} rest={} sha={} in_data={}", n, rest, sha256_hex(&buf[..n]), ind as u8).unwrap();
        }
        Err(_) => {
            writeln!(out, "K status=invalid out=0 rest=0 sha=- in_data={}", ind as u8).unwrap();
        }
    }
}

fn handle_chunked_split(payload: &[u8], keep: bool, out: &mut dyn Write) {
    let np = u32::from_le_bytes([payload[0], payload[1], payload[2], payload[3]]) as usize;
    let mut pos = 4usize;
    let mut pieces: Vec<&[u8]> = Vec::new();
    for _ in 0..np {
        let pl = u32::from_le_bytes([payload[pos], payload[pos+1], payload[pos+2], payload[pos+3]]) as usize;
        pos += 4;
        pieces.push(&payload[pos..pos+pl]);
        pos += pl;
    }
    let mut d = if keep { ChunkedDecoder::keeping_trailers() } else { ChunkedDecoder::new() };
    let mut acc: Vec<u8> = Vec::new();
    let mut tail: Vec<u8> = Vec::new();
    let mut state = 0i64; // 0 more, 1 done, 2 invalid
    for (idx, piece) in pieces.iter().enumerate() {
        let mut pb = piece.to_vec();
        match d.decode(&mut pb) {
            Ok(Chunked::More { out: n }) => { acc.extend_from_slice(&pb[..n]); }
            Ok(Chunked::Done { out: n, rest }) => {
                acc.extend_from_slice(&pb[..n]);
                tail.extend_from_slice(&pb[n..n + rest]);
                for p2 in &pieces[idx+1..] { tail.extend_from_slice(p2); }
                state = 1;
                break;
            }
            Err(_) => { state = 2; break; }
        }
    }
    let ind = d.in_data();
    let st = match state { 0 => "more", 1 => "done", _ => "invalid" };
    let sha = if state == 2 { "-".to_string() } else { sha256_hex(&acc) };
    writeln!(out, "K split status={} out={} rest={} sha={} restsha={} in_data={}", st, acc.len(), tail.len(), sha, sha256_hex(&tail), ind as u8).unwrap();
}

fn handle_stream(payload: &[u8], response: bool, out: &mut dyn Write) {
    let np = u32::from_le_bytes([payload[0], payload[1], payload[2], payload[3]]) as usize;
    let mut pos = 4usize;
    let mut acc: Vec<u8> = Vec::new();
    let mut hs: Vec<verilith_http::Header> = Vec::new();
    for _ in 0..np {
        let pl = u32::from_le_bytes([payload[pos], payload[pos+1], payload[pos+2], payload[pos+3]]) as usize;
        pos += 4;
        let piece = &payload[pos..pos+pl];
        pos += pl;
        acc.extend_from_slice(piece);
        if response {
            let _ = parse_response(&acc, false, false, &mut hs);
        } else {
            let _ = parse_request_with(&acc, 0, 100, &mut hs);
        }
    }
    let mut line = String::new();
    if response {
        match parse_response(&acc, false, false, &mut hs) {
            Ok(Status::Complete(resp)) => {
                let ro = resp.reason().as_ptr() as usize - acc.as_ptr() as usize;
                let rl = resp.reason().len();
                let rh = fnv_bytes(&acc[ro..ro+rl]);
                let (bk, bl) = body_kind(resp.body);
                let hh = fnv_headers(&acc, &hs);
                line.push_str(&format!("P status=C err=0 head={} body={}:{} nh={} m=0:{:x} t=0:{:x} r={}:{:x} code={} minor={} hh={:x}\n",
                    resp.head_len, bk, bl, hs.len(), fnv_bytes(&[]), fnv_bytes(&[]), rl, rh, resp.status(), resp.minor_version(), hh));
            }
            Ok(Status::Partial) => line.push_str("P status=P err=0 head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 code=0 minor=0 hh=0\n"),
            Err(e) => line.push_str(&format!("P status=E err={} head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 code=0 minor=0 hh=0\n", err_code(e))),
        }
        out.write_all(line.as_bytes()).unwrap();
        return;
    }
    match parse_request_with(&acc, 0, 100, &mut hs) {
        Ok(Status::Complete(req)) => {
            let mo = req.method().as_ptr() as usize - acc.as_ptr() as usize;
            let ml = req.method().len();
            let to = req.target().as_ptr() as usize - acc.as_ptr() as usize;
            let tl = req.target().len();
            let mh = fnv_bytes(&acc[mo..mo+ml]);
            let th = fnv_bytes(&acc[to..to+tl]);
            let rh = fnv_bytes(&[]);
            let (bk, bl) = body_kind(req.body);
            let hh = fnv_headers(&acc, &hs);
            line.push_str(&format!("P status=C err=0 head={} body={}:{} nh={} m={}:{:x} t={}:{:x} r={}:{:x} code=0 minor={} hh={:x}\n",
                req.head_len, bk, bl, hs.len(), ml, mh, tl, th, 0usize, rh, req.minor_version(), hh));
        }
        Ok(Status::Partial) => line.push_str("P status=P err=0 head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 code=0 minor=0 hh=0\n"),
        Err(e) => line.push_str(&format!("P status=E err={} head=0 body=0:0 nh=0 m=0:0 t=0:0 r=0:0 code=0 minor=0 hh=0\n", err_code(e))),
    }
    out.write_all(line.as_bytes()).unwrap();
}

fn main() {
    let mut data = Vec::new();
    io::stdin().read_to_end(&mut data).unwrap();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    let mut pos = 0usize;
    while pos < data.len() {
        let tag = data[pos];
        pos += 1;
        let len = u32::from_le_bytes([data[pos], data[pos+1], data[pos+2], data[pos+3]]) as usize;
        pos += 4;
        let payload = &data[pos..pos + len];
        pos += len;
        if tag <= 4 {
            handle_parse(tag, payload, &mut out);
        } else if tag == 5 {
            handle_chunked_one(payload, false, &mut out);
        } else if tag == 6 {
            handle_chunked_split(payload, false, &mut out);
        } else if tag == 7 {
            handle_stream(payload, false, &mut out);
        } else if tag == 8 {
            handle_chunked_one(payload, true, &mut out);
        } else if tag == 9 {
            handle_chunked_split(payload, true, &mut out);
        } else if tag == 10 {
            handle_stream(payload, true, &mut out);
        } else {
            writeln!(out, "?").unwrap();
        }
    }
}
