use std::hint::black_box;
use std::time::Instant;
use verilith_http::{
    parse_request, parse_response, Body, Chunked, ChunkedDecoder, Header, Status,
};

fn rd32(p: &[u8]) -> u32 {
    u32::from_le_bytes([p[0], p[1], p[2], p[3]])
}

fn main() {
    let path = std::env::args().nth(1).expect("bundle path");
    let data = std::fs::read(path).expect("read bundle");
    let count = rd32(&data);
    let mut pos = 4usize;
    let mut headers: Vec<Header> = Vec::with_capacity(100);
    let mut sink: u64 = 0;
    for idx in 0..count {
        let kind = data[pos];
        pos += 1;
        let len = rd32(&data[pos..]) as usize;
        pos += 4;
        let buf = &data[pos..pos + len];
        pos += len;
        let iters: u64 = if kind == 2 { 20000 } else if len < 100 { 200000 } else { 100000 };
        let rounds: u64 = 2000;
        let mut chk: u64 = 0;
        let t0;
        let t1;
        if kind == 0 {
            for _ in 0..rounds {
                match parse_request(black_box(buf), &mut headers).unwrap() {
                    Status::Complete(r) => {
                        let b = match r.body {
                            Body::Empty => 0u64,
                            Body::Length(n) => 1 + n,
                            Body::Chunked => 2,
                            Body::Close => 3,
                        };
                        chk ^= r.head_len as u64 + b + headers.len() as u64;
                    }
                    Status::Partial => chk ^= 1,
                }
            }
            let start = Instant::now();
            for _ in 0..iters {
                match parse_request(black_box(buf), &mut headers).unwrap() {
                    Status::Complete(r) => {
                        let b = match r.body {
                            Body::Empty => 0u64,
                            Body::Length(n) => 1 + n,
                            Body::Chunked => 2,
                            Body::Close => 3,
                        };
                        chk ^= r.head_len as u64 + b + headers.len() as u64;
                    }
                    Status::Partial => chk ^= 1,
                }
            }
            t0 = start;
            t1 = Instant::now();
        } else if kind == 1 {
            for _ in 0..rounds {
                match parse_response(black_box(buf), false, false, &mut headers).unwrap() {
                    Status::Complete(r) => {
                        let b = match r.body {
                            Body::Empty => 0u64,
                            Body::Length(n) => 1 + n,
                            Body::Chunked => 2,
                            Body::Close => 3,
                        };
                        chk ^= r.head_len as u64 + b + headers.len() as u64;
                    }
                    Status::Partial => chk ^= 1,
                }
            }
            let start = Instant::now();
            for _ in 0..iters {
                match parse_response(black_box(buf), false, false, &mut headers).unwrap() {
                    Status::Complete(r) => {
                        let b = match r.body {
                            Body::Empty => 0u64,
                            Body::Length(n) => 1 + n,
                            Body::Chunked => 2,
                            Body::Close => 3,
                        };
                        chk ^= r.head_len as u64 + b + headers.len() as u64;
                    }
                    Status::Partial => chk ^= 1,
                }
            }
            t0 = start;
            t1 = Instant::now();
        } else {
            let mut work = vec![0u8; len];
            for _ in 0..rounds {
                work.copy_from_slice(buf);
                let mut d = ChunkedDecoder::new();
                match d.decode(&mut work).unwrap() {
                    Chunked::More { out } => chk ^= out as u64,
                    Chunked::Done { out, rest } => chk ^= (out as u64) ^ ((rest as u64) << 32),
                }
            }
            let start = Instant::now();
            for _ in 0..iters {
                work.copy_from_slice(buf);
                let mut d = ChunkedDecoder::new();
                match d.decode(&mut work).unwrap() {
                    Chunked::More { out } => chk ^= out as u64,
                    Chunked::Done { out, rest } => chk ^= (out as u64) ^ ((rest as u64) << 32),
                }
            }
            t0 = start;
            t1 = Instant::now();
        }
        let elapsed = t1.duration_since(t0).as_nanos() as u64;
        println!("entry {} iters {} ns {}", idx, iters, elapsed);
        sink ^= black_box(chk);
    }
    black_box(sink);
}
