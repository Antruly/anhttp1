# anhttp1

用 **AnLang** 实现的零拷贝、可复用缓冲的 HTTP/1.1（RFC 9112）消息头部解析器库：
请求/响应头解析、body framing 判定与 chunked 解码。只做解析器，不含 socket / IO /
事件循环。语义对齐 **verilith-http 0.1.0**（严格模式：拒绝 CL+TE、裸 LF/CR、
obs-fold、冒号前空白、重复/不一致的 Content-Length、HTTP/1.0 带 TE、缺失/重复
Host 等），错误分类与 `is_framing()` 也与 verilith 一致。

- 作者：Antruly
- 许可：MIT（见 `LICENSE`）
- 参考物：`~/projects/anhttp1-refs/verilith-http-0.1.0`、`~/projects/anhttp1-refs/picohttpparser`
- 工具链快照：`~/projects/anhttp1-refs/toolchain/{anlangc,std}`

---

## 1. 目录结构

```text
anhttp1/
  Makefile               build / check / fmt / test / diff-test / split-test / bench / clean
  anlang.toml            name = "anhttp1", entry = "src/main.anl"
  .vscode/settings.json  format.command / includeDirs 指向工具链快照
  LICENSE
  README.md
  docs/BENCHMARKS.md     性能测量协议、完整结果与瓶颈分析
  scripts/clang_o3.sh    ANLANG_CLANG 包装脚本（-O3 -march=native）
  src/
    model.anl           结果/选项/常量/访问器
    scan.anl            字符类、标量 + u8x16 SIMD 扫描器
    parse.anl           请求行/状态行/头部/framing/diagnose
    api.anl             parse_request / parse_request_with / parse_response / parse_response_with
    chunked.anl         ChunkedDecoder（vec 句柄）+ 状态机
    stream.anl          增量输入便利接口（累积缓冲后复用一次性解析）
    sha256.anl          纯 AnLang SHA-256（测试 CLI 用来输出解码体摘要）
    main.anl            verdict CLI 驱动（供差分/向量/split 测试使用）
  tests/
    logic_test.anl      AnLang 单元/断言测试
    vectors.py          手工期望向量表（verilith parse/smuggling/native.c/pico 形状）
    vectors_test.py
    corpus.py           确定性语料（固定向量 + 变异/生成）
    diff_test.py        与 verilith 差分对拍（7404 条）
    split_test.py       头部流式切分、last_len 增量、chunked 全切分（7110 组）
    run_tests.sh
    diff/               Rust 差分工具（path 依赖 verilith-http）
    bench/              bench_pico.c / bench_verilith.rs / bench_anhttp1.anl / messages.py
```

## 2. 快速开始

```sh
make check          # anlangc check
make build          # 生成 build/anhttp1 与 build/logic_test
make test           # logic_test + vectors + 差分 + split-invariance
make diff-test      # 只跑 verilith 差分（7404 条记录）
make split-test     # 只跑切分不变性
make bench          # 三套基准交替 15 轮取中位数
```

Makefile 默认：

```make
ANLANGC ?= /home/zwy/projects/anhttp1-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp1-refs/toolchain/std
ANLANG_CLANG ?= $(CURDIR)/scripts/clang_o3.sh   # anlangc 默认 -O2，这里注入 -O3 -march=native
```

## 3. AnLang API

### 3.1 解析入口

`src/api.anl`（结果类型/常量/访问器在 `src/model.anl`）：

```text
(import "../src/api.anl"
  (only parse_request parse_request_with parse_response parse_response_with))
(import "../src/model.anl"
  (only parse_result parse_options default_options
        status_partial status_complete status_error
        err_method err_target err_version err_status err_newline
        err_header_name err_header_value err_too_many_headers
        err_content_length err_transfer_encoding
        err_content_length_and_transfer_encoding
        err_transfer_encoding_http10 err_host err_chunked
        error_is_framing error_message
        body_empty body_length body_chunked body_close
        header_count header_name header_value))

(fn parse_request        (buf string) (hdrs i64)                    (ret parse_result) (effects alloc))
(fn parse_request_with   (buf string) (hdrs i64) (opts parse_options) (ret parse_result) (effects alloc))
(fn parse_response       (buf string) (hdrs i64) (head bool) (connect bool) (ret parse_result) (effects alloc))
(fn parse_response_with  (buf string) (hdrs i64) (max_headers u64) (head bool) (connect bool)
                                                                     (ret parse_result) (effects alloc))
```

- `hdrs` 是调用方用 `(vec.new_u32 cap)` 创建的 `std.vec`（u32）句柄，可跨请求复用；
  每次解析开头 `vec.clear_u32`。
- `parse_request` = `last_len=0, max_headers=100`（verilith `DEFAULT_MAX_HEADERS`）。
- `parse_request_with` 的 `parse_options`：
  - `last_len u64`：pico/verilith 的增量增长缓冲提示，0 表示完整解析；
    非 0 时，若新字节中还没有 `CRLFCRLF` 则直接返回 `Partial`（完全照 verilith
    `request_resume` 的语义与线性时间性质）。
  - `max_headers u64`：头部行数上限（超出返回 `ERR_TOO_MANY_HEADERS`）。
- `parse_response` 照 `api.rs`：`head_request`（请求是 HEAD）与 `connect_request`
  （请求是 CONNECT）影响 RFC 9112 §6.3 的 body framing；默认最多 100 个头。
- 解析函数不分配 Rust 式对象；除调用方传入的 `hdrs` vec 扩容外不分配内存。

### 3.2 `parse_result` 字段

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `status` | `i64` | 0 = Partial，1 = Complete，2 = Error |
| `err` | `i64` | 0 或 `ERR_*`（1..14） |
| `method_off`, `method_len` | `u64` | method 在 `buf` 中的偏移/长度（请求） |
| `target_off`, `target_len` | `u64` | target（请求） |
| `reason_off`, `reason_len` | `u64` | reason phrase（响应） |
| `minor_version` | `u64` | `HTTP/1.x` 的 x |
| `http_status` | `u64` | 响应状态码（0..999） |
| `head_len` | `u64` | 头部长度；body 从 `buf[head_len..]` 开始 |
| `body_kind` | `u64` | `body_empty=0 / body_length=1 / body_chunked=2 / body_close=3` |
| `body_len` | `u64` | `body_length` 时的 Content-Length |
| `header_count` | `u64` | 头部数量 |

所有 span 都是字节偏移；用 `str.slice buf off len` 得到**零拷贝视图**。
`Partial` / `Error` 时其余字段为 0。

### 3.3 头部 span 表与访问器

`hdrs` vec 的布局为每条头 4 个 `u32`：

```text
[name_off, name_len, value_off, value_len]
```

value 已去掉首尾 OWS（SP/HTAB），与 verilith 一致。访问器：

```text
(header_count hdrs)              -> u64
(header_name_off hdrs i)         -> u64
(header_name_len hdrs i)         -> u64
(header_name buf hdrs i)         -> string   ; str.slice 视图
(header_value buf hdrs i)        -> string   ; str.slice 视图
```

### 3.4 用法示例

```text
(anl 1
  (module example.parse)
  (import "../src/api.anl" (only parse_request))
  (import "../src/model.anl"
    (only status_complete status_partial status_error
          body_kind body_length header_count header_name header_value))
  (fn main (params) (ret u32) (effects io alloc)
    (let h (vec.new_u32 (const u64 400)))
    (let buf "POST /upload HTTP/1.1\r\nHost: example.com\r\nContent-Length: 5\r\n\r\nhello")
    (let r (call parse_request buf h))
    (if (eq (get r status) (call status_complete))
      (do
        (let mo (get r method_off))
        (let ml (get r method_len))
        (println (str.slice buf mo ml))         ; POST
        (println (get r head_len))              ; 63
        (println (get r body_kind))             ; 1 (BODY_LENGTH)
        (println (get r body_len))              ; 5
        (println (get r header_count))          ; 2
        (println (call header_name buf h (const u64 0)))   ; Host
        (println (call header_value buf h (const u64 0)))  ; example.com
        )
      (do))
    (drop r)
    (vec.free_u32 h)
    (return (const u32 0))))
```

### 3.5 错误码与 `is_framing`

| 常量函数 | 数值 | 含义 | `is_framing` |
| --- | ---: | --- | --- |
| `err_method()` | 1 | method 不是 token + 单个 SP | 否 |
| `err_target()` | 2 | target 为空/含非法字节/后接非单个 SP | 否 |
| `err_version()` | 3 | 非 `HTTP/1.<digit>` | 否 |
| `err_status()` | 4 | 状态码非 3 位数字或 reason 非法 | 否 |
| `err_newline()` | 5 | 裸 LF / 裸 CR，行未以 CRLF 结束 | 否 |
| `err_header_name()` | 6 | 头名空/非 tchar/冒号前空白/obs-fold | 否 |
| `err_header_value()` | 7 | 头值含非法字节 | 否 |
| `err_too_many_headers()` | 8 | 超过 `max_headers` | 否 |
| `err_content_length()` | 9 | CL 非 1..19 位十进制、重复但不同值、近似名 `Content_Length` | **是** |
| `err_transfer_encoding()` | 10 | TE 非 token 列表、多行 TE、近似名 `Transfer_Encoding`、请求中 chunked 缺失/非最后/重复 | **是** |
| `err_content_length_and_transfer_encoding()` | 11 | CL 与 TE 同时出现 | **是** |
| `err_transfer_encoding_http10()` | 12 | HTTP/1.0 带 TE | **是** |
| `err_host()` | 13 | HTTP/1.1 缺少 Host、Host 出现多次 | **是** |
| `err_chunked()` | 14 | chunked body 畸形（见 `chunked.anl` 返回 status=2） | 否 |

`(call error_is_framing code)` 对 9,10,11,12,13 返回 true；`error_message(code)`
返回与 verilith 相同的英文描述。

### 3.6 Chunked 解码器

`src/chunked.anl`：

```text
(import "../src/chunked.anl"
  (only chunked_new chunked_keeping_trailers chunked_decode
        chunked_free chunked_in_data))
(import "../src/model.anl" (only chunked_result))

;; 解码器状态保存在一个小 vec 句柄中：[state, n_lo, n_hi, keep_trailers]
(let dec (call chunked_new))                 ; 或 (call chunked_keeping_trailers)
(let buf (vec.new_u32 (const u64 8192)))     ; 每个 u32 元素是一个字节 (0..255)
(let ok (vec.append_str_u32 buf body))       ; 调用方把待解码字节装入 vec
(let r (call chunked_decode dec buf len))    ; 原地解码到 buf 前部
;; r.status: 0 More, 1 Done, 2 Invalid；r.out：解码出的 body 字节数；
;; r.rest：Done 时紧接着 body 后的未消费字节数（已移到 out 之后）。
;; (call chunked_in_data dec) 判断是否正处于 chunk data 中
(call chunked_free dec)
(vec.free_u32 buf)
```

- 状态机与 verilith `chunked::CState` 一一对应（22 个状态），严格 CRLF、chunk
  扩展语法（BWS / token / quoted-string）、trailers、`0` 块、64 位上溢拒绝、
  `ffffffffffffffff` 可接受、chunk data 后必须紧跟 CRLF、逐字节切分与一次性
  解码结果一致；Invalid 时解码器状态保持不变。
- `chunked_keeping_trailers` 在到达 trailer 段起点（`TrStart`，即消费完
  `0\r\n` 之后）停止，`rest` 包含 trailers 与最终 CRLF（pico `consume_trailer=0`
  语义）。
- 由于 AnLang 字符串不可变，可变缓冲用 `std.vec` 的 u32 字节单元表示。

### 3.7 增量 / 切分输入

两种方式：

1. **`parse_request_with` + `last_len`**：与 verilith `request_resume` 一致，用于
   同一增长缓冲上的重复调用；只在新字节中出现 `CRLFCRLF` 时才真正解析，逐字节
   喂入总时间线性。
2. **`src/stream.anl`**：任意切分都得到与一次性解析完全相同的最终判定：

```text
(import "../src/stream.anl"
  (only stream_new stream_feed_request stream_feed_response stream_bytes stream_free))
(fn stream_feed_request  (h i64) (chunk string) (hdrs i64)                  (ret parse_result) (effects alloc))
(fn stream_feed_response (h i64) (chunk string) (hdrs i64) (head bool) (connect bool) (ret parse_result) (effects alloc))
(fn stream_bytes         (h i64)                                           (ret string)       (effects alloc))
```

它把字节累积在 vec 中并对当前完整前缀复用一次性解析；热路径仍是一次性整缓冲解析。

## 4. 解析规则（与 verilith-http 严格模式一致）

- 请求行：`method SP target SP HTTP/1.<digit> CRLF`；method 是 1+ tchar 后接单个
  SP；target 字节集 `0x21..=0x7E` 或 `>=0x80`（SP/控制字符终止）；版本必须
  `HTTP/1.` + 一位数字；恰好一个 SP；严格 CRLF。请求行前允许并跳过若干空行
  （仅 CRLF 空行；裸 LF/CR 拒绝）。
- 状态行：`HTTP/1.<digit> SP 3DIGIT SP [reason-phrase] CRLF`；reason 可省略
  （包括省略状态码后的 SP）；reason 字节集为 `HTAB / SP / VCHAR / obs-text`，
  不含 DEL 和 C0 控制字符。
- 头部行：`field-name ":" OWS field-value OWS CRLF`；field-name 非空且全为
  tchar（拒绝冒号前空白、行首空白/obs-fold、空名）；value 允许
  `HTAB | (0x20..=0x7E) | (0x80..=0xFF)`，去掉首尾 OWS；严格 CRLF。
- 头数上限默认 100（`parse_request_with` / `parse_response_with` 可配）。
- Content-Length：去 OWS 后为 1..19 位纯十进制数字，值 ≤ 9999999999999999999；
  重复出现必须数值相同；`Content_Length` 近似名拒绝。
- Transfer-Encoding：仅允许一行；值为逗号分隔 token 列表（允许空元素、前后/元素间
  OWS）；`chunked` 不得重复且其后不得再有 coding（不限请求/响应，verilith 的
  `te_add` 规则）；请求中必须存在且最后一个是 `chunked`；HTTP/1.0 带 TE 拒绝；
  `Transfer_Encoding` 近似名拒绝。参数（`;q=`）与 quoted coding 拒绝。
- Host：HTTP/1.1 请求恰有一个；HTTP/1.0 至多一个（响应不检查 Host）。
- 响应 body framing（顺序同 verilith `response_body` / `diagnose::framing`）：
  - CL+TE 或 HTTP/1.0+TE 先报错（HTTP/1.0+TE 优先于 CL+TE）；
  - HEAD / 1xx / 204 / 304 / CONNECT 的 2xx 响应 => `Empty`（冲突检查仍先做）；
  - TE 且 `chunked` 最后 => `Chunked`；TE 但非 chunked => `Close`；
  - CL => `Length(n)`；否则 `Close`。
- 请求 body framing：
  - 先报逐头错误（CL 非法/不一致、TE 非法/多行、下划线近似名）；
  - Host 规则 -> TE over HTTP/1.0 -> CL+TE -> 请求 TE 未以 chunked 结尾；
  - TE => `Chunked`；CL => `Length(n)`；否则 `Empty`。
- chunked body 严格语法、64 位上溢、trailers 严格 CRLF；详见 `src/chunked.anl`。

### 4.1 与 picohttpparser 的差异（同 verilith）

obsolete line folding、裸 LF、多 SP 请求行、冒号前空白、CL+TE 等均拒绝；
incomplete (-2/Partial) 时不写 out 结果；repeated equal Content-Length 接受（RFC
9110 允许，pico 行为不同）；Host 在请求 API 中检查（pico 不检查）。

## 5. 正确性验证

- `tests/logic_test.anl`：AnLang 内断言 API、访问器、错误码、framing、chunked
  切分/keep_trailers、SHA-256。
- `tests/vectors.py` + `vectors_test.py`：117 条手工期望向量，来源：
  - verilith `tests/parse.rs`、`tests/smuggling.rs`、`tests/c/native.c`
  - picohttpparser `test.c` 的典型形状（参考物目录中未提供 `test.c` 文件，测试
    表按其请求/响应/前缀/头行为移植，并按 verilith 严格语义修正差异项）
  - 覆盖 Complete/Partial/Err(code)、head_len、framing、头数、chunked 结果。
- `tests/diff_test.py`：**7404 条**记录（固定向量 + 7000+ 变异/生成请求/响应/截断/
  chunked/选项/流式切分）与 verilith-http 逐条比对 verdict 行（状态/错误码/
  head_len/framing/头数/方法/target/reason 哈希/头列表哈希/chunked 解码 sha256），
  零差异。
- `tests/split_test.py`：
  - 合法请求的每个真前缀 -> `Partial`（parse.rs GET、响应等）；
  - 1233 个头部流式切分用例（每个切点、逐字节、双切点）最终 verdict 与一次性一致；
  - 2206 条 `parse_request_with(last_len)` 逐字节/二分切分用例，且与 verilith 一致；
  - 7110 组 chunked 切分（每个 (i,j) 及逐字节、普通/keep_trailers），全部与一次性
    结果一致并与 verilith 一致。
- 响应 HEAD/CONNECT/1xx/204/304 framing 规则由 `vectors` 与差分语料覆盖。

## 6. 性能

完整协议、机器信息、编译选项与每条消息分析见 [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md)。
摘要（Intel Core Ultra 5 125H，clang 18.1.3，rustc 1.100.0，15 轮交替中位数；
AnLang 用 `anlangc build` 并注入 `-O3 -march=native`；Rust/C 同样 `-O3` /
`target-cpu=native`；`taskset -c 0`）：

| 消息 | 字节 | pico ns | verilith ns | anhttp1 ns | anhttp1 MB/s | pico/anhttp1 | verilith/anhttp1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| minimal_get | 37 | 27.4 | 38.9 | 26.5 | 1397.5 | 1.03x | 1.47x |
| browser_req | 1245 | 289.8 | 266.6 | 242.1 | 5142.5 | 1.20x | 1.10x |
| big_100_headers | 7572 | 1599.7 | 1480.1 | 1253.6 | 6040.0 | 1.28x | 1.18x |
| post_cl | 1205 | 83.9 | 89.7 | 81.3 | 14820.9 | 1.03x | 1.10x |
| chunked_req | 4404 | 90.7 | 96.6 | 101.4 | 43423.6 | 0.89x | 0.95x |
| response_reason | 440 | 176.5 | 162.0 | 166.6 | 2640.7 | 1.06x | 0.97x |
| chunked_decode_4k | 4229 | 225.4 | 540.1 | 3246.9 | 1302.5 | 0.07x | 0.17x |

**没有达到 ≥2× pico 且 ≥2× verilith 的目标。** 实际头部解析为 pico 的
0.89–1.28×（部分消息略慢、多数 1.03–1.28×）与 verilith 的 0.95–1.47×。
原因与需要的编译器原语见下一节与 `docs/BENCHMARKS.md`；chunked 解码基准还受
`std.vec` 以 u32 单元存字节、缺少原地 memmove/字节缓冲原语的影响（拷贝占主要
开销，解码器状态机在逐字节读 u32 单元上也比 C/Rust 的直接字节数组贵得多）。

## 7. 需要的编译器原语（未修改编译器，仅报告）

1. **u8x32 / AVX2 向量**：`simd.load_str32`、`splat_u8_32`、`eq/lt/gt/and/or/xor/not`、
   `movemask32`（返回 u32），核心以 `<32 x i8>` 生成；期望 LLVM IR：
   `@anl_simd_load_str32(ptr, i64 len, i64 off) -> <32 x i8>`，比较用
   `icmp eq/ult/ugt <32 x i8>`，`movemask` 用 `icmp slt <32 x i8> v, zeroinitializer`
   + `bitcast <32 x i1> to i32`。需要构建时能传 `-mavx2`（当前 `anlangc build`
   硬编码 `-O2`，只能用 `ANLANG_CLANG` 包装脚本注入 `-O3 -march=native`；
   建议增加 `--target-cpu`/`--cflags` 选项）。
2. **字节表查表 / shuffle**：`simd.shuffle_u8(x, table)`（`pshufb`）或
   `simd.lookup_class(x, class_table)`，用于把 tchar/value 分类从 8–12 条向量
   比较压缩到 2–3 条；或直接暴露 `pcmpestri/pcmpistri` 包装（pico 用它每条
   16B 只需一条指令完成范围/多字符查找，这是当前 2× 差距的主要来源）。
3. **无界检查快速 load / 范围比较原语**：`simd.load_str16_unchecked(s, off)`
   （调用方已证明 bounds）以及 `simd.le/ge/min/max` 或单指令范围比较，避免每次
   `load_str16` 的 len/off 分支和 `lt` 展开为 min+cmpeq 两条指令。
4. **vec 字节缓冲与原地搬移**：`vec.as_slice_u32` / `vec.copy_within_u32(dst, src, n)`
   （底层 `memmove`）或直接可变的 `bytes` 缓冲类型，供 `ChunkedDecoder` 原地
   解码使用；目前 `vec.get_u32/set_u32` 每字节约 10–15 条指令，4KB chunked 解码
   约 70k instructions/iter，而头部解析约 3.0k instructions/parse（browser）。
   同时有 `vec.set_u32_3` 后已从 ~15 降至 ~10.8 instr/byte，但仍远高于 C 数组。
5. **（可选）SIMD 扫描循环的 32 字节宽 load 与 `str.find_special` 内联循环**：
   当前 `str.find_special` 快路径只处理一个 16B 块，未命中即调用 noinline 慢
   函数，不适合逐块扫描循环。

## 8. 未验证项 / 限制

- 依赖工具链快照，未在其它 AnLang 版本或架构上测试。
- AnLang `string` 不可变，`ChunkedDecoder` 的可变缓冲用 `std.vec` 的 u32 字节
  单元表示；因此“原地”是相对于调用方 vec 内容而言，且性能低于字节数组。
- 头部 vec 的 span 偏移用 `u32` 存储，支持单条输入 < 4GB；错误时解析函数已做
  诊断二次遍历（冷路径），不保证头部 vec 在 Partial/Error 时内容有意义
  （只在 Complete 时有效，`parse_result.header_count` 才是权威数量）。
- 大端平台 / 非 x86 的 `simd.*` 实现依赖工具链，未验证。
- chunked 解码基准包含把输入装入 u32 vec 的拷贝成本（与 verilith/pico 基准的
  重置拷贝口径一致但表示更贵）；chunked 解码器未实现任务建议中的“SIMD 找
  CRLF + SWAR 解析 hex”（需要先把 u32 缓冲里的字节视图变成连续字节视图）。
- 未做 fuzzing（差分语料 7404 条 + split 7110 组为确定性测试）。
