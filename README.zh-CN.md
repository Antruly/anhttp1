<div align="center">

# anhttp1

### 用 AnLang 实现的零拷贝 HTTP/1.1 消息头解析器与 chunked 解码器

**严格遵循 RFC 9112 的请求/响应头解析、body framing 判定与 chunked 解码，使用调用方复用的缓冲区 —— 不包含 socket、I/O 或事件循环。**

[![MIT License](https://img.shields.io/badge/license-MIT-f4c430?style=flat-square)](LICENSE)
[![CI](https://github.com/Antruly/anhttp1/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Antruly/anhttp1/actions/workflows/ci.yml)
[![AnLang](https://img.shields.io/badge/AnLang-1-22d3ee?style=flat-square)](https://github.com/Antruly/AnLang)
[![Status](https://img.shields.io/badge/status-pre--1.0%20%C2%B7%20in%20development-orange?style=flat-square)](#当前状态)

[English](README.md) · **简体中文**

[概述](#概述) · [快速开始](#快速开始) · [API](#api) · [合规性](#合规性) · [基准测试](#基准测试) · [文档](#文档)

</div>

> [!NOTE]
> anhttp1 只做解析器，不做服务器也不做传输层。它读取不可变字节切片，为每个头部
> 字段行向调用方传入的 `std.vec`（`u32`）写入一个行起始偏移（span），返回
> `parse_result`；除 span 向量扩容外不分配内存。

## 概述

anhttp1 用一个小型、无第三方依赖的 AnLang 代码库实现 RFC 9112 消息头语法：

- **请求与响应**：请求行、状态行、头部字段、body framing（`Content-Length`、
  `Transfer-Encoding`、Host、HEAD/CONNECT/1xx/204/304 规则）一遍完成。
- **默认严格**：拒绝裸 LF/CR、obs-fold、冒号前空白、非 token 头名、非法头值字节、
  冲突或非法 `Content-Length`、HTTP/1.0 中的 `Transfer-Encoding`、缺失/重复 Host、
  CL+TE 冲突等。
- **对齐 llhttp 合规性**：功能基准是 **verilith-http 0.1.0 严格模式**（7117 条差分
  记录），并额外与 **llhttp 9.5.0 严格模式** 对拍（6700 条记录）。所有 llhttp
  差异都归入 `docs/COMPLIANCE.md` 记录的 11 类 RFC 白名单。
- **Chunked 解码器**：与 verilith-http `CState` 一致的 22 状态严格状态机，在紧凑
  可变 `bytes` 缓冲上原地解码，包含 chunk 扩展、trailers、64 位上溢拒绝、逐字节
  切分不变性，以及完整标准 chunked body 的快速路径（64 位大小行识别、流水化
  payload CRLF/下一行字载入、256 字节负载内联拷贝）。
- **SIMD 友好**：u8x32 向量掩码解析头名/头值，融合的 32 字节头行快速路径，
  framing 头名使用 64 位无分支比较；不常见形状自动回退到完整标量解析器。
- **零拷贝 span**：每个头字段行在调用方 `std.vec` 中保存一个行起始字节偏移；
  `header_name`/`header_value` 从已验证的行扫描出名称/值 span（并裁剪 OWS），
  `str.slice` 直接返回输入缓冲区视图。

## 快速开始

要求：AnLang 工具链（`anlangc` + 标准库）。Makefile 默认使用本机工作区快照，
可覆盖：

```sh
make check                 # 静态检查
make build                 # 构建 build/anhttp1 与 build/logic_test（--cpu native）
make test                  # logic、vectors、verilith 差分、split、llhttp 差分
make build-bench           # pico（-O3 与 -O3 -march=native）、verilith、anhttp1
make bench                 # 五列交替基准
make lib                   # C ABI 共享库 build/libanhttp1.so（--shared）
make capi-test             # C ABI ctypes + C11 smoke 测试
make stream-oracle         # 构建 llhttp 流式 oracle 与 stream_trace
make stream-test           # 流式事件差分与 C ABI 流式测试
make bench-stream          # 完整消息流式基准（对比 llhttp）
make bench-capi            # 可选的 C ABI 微基准（对比 llhttp）
```

工具链覆盖：

```make
ANLANGC ?= /home/zwy/projects/anhttp1-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp1-refs/toolchain/std
CC ?= clang
CPU ?= native
PICO_DIR ?= /home/zwy/projects/anhttp1-refs/picohttpparser
LLHTTP_DIR ?= /home/zwy/projects/anhttp1-refs/llhttp/gen
```

verdict CLI（`build/anhttp1`）从 stdin 读取二进制记录流，供各测试脚本调用：

```sh
printf 'GET / HTTP/1.1\r\nHost: example.com\r\n\r\n' | build/anhttp1
```

## API

源码位于 [`src/`](src)：`model.anl`（类型/常量/访问器）、`scan.anl`（字符类与
SIMD 掩码）、`parse.anl`、`api.anl`、`chunked.anl`、`stream.anl`、
`sha256.anl`（测试 CLI）与 `main.anl`（测试 CLI）。

### request / response 解析

```anl
(import "../src/api.anl"
  (only parse_request parse_request_with parse_response parse_response_with))
(import "../src/model.anl"
  (only parse_result parse_options default_options
        status_partial status_complete status_error
        body_empty body_length body_chunked body_close
        header_count header_name header_value))

(let h (vec.new_u32 (const u64 400)))          ; 可跨请求复用的头部 span 表
(let buf "POST /upload HTTP/1.1\r\nHost: example.com\r\nContent-Length: 5\r\n\r\nhello")
(let r (call parse_request buf h))

;; r.status: 0=Partial，1=Complete，2=Error；r.err 为 0 或 ERR_*
(if (eq (get r status) (call status_complete))
  (do
    (println (str.slice buf (get r method_off) (get r method_len))) ; POST
    (println (get r head_len))                                      ; 65
    (println (get r body_kind))                                     ; 1 (BODY_LENGTH)
    (println (get r body_len))                                      ; 5
    (println (get r header_count))                                  ; 2
    (println (call header_name buf h (const u64 0)))                ; Host
    (println (call header_value buf h (const u64 0))))              ; example.com
  (do))
(drop r)
(vec.free_u32 h)
```

函数签名：

```text
(fn parse_request        (buf string) (hdrs i64)                    (ret parse_result) (effects alloc))
(fn parse_request_with   (buf string) (hdrs i64) (opts parse_options) (ret parse_result) (effects alloc))
(fn parse_response       (buf string) (hdrs i64) (head bool) (connect bool) (ret parse_result) (effects alloc))
(fn parse_response_with  (buf string) (hdrs i64) (max_headers u64) (head bool) (connect bool)
                                                                     (ret parse_result) (effects alloc))
```

`hdrs` 由调用方用 `(vec.new_u32 cap)` 创建，每次解析开头 `vec.clear_u32`；每条头
写入一个 `u32`：该字段行行首的字节偏移。访问器 `header_name buf hdrs i` 与
`header_value buf hdrs i` 从已校验行派生名称与去除 OWS 的值，返回零拷贝
`str.slice` 视图。

`parse_result` 字段：`status`、`err`、`method_off`、`method_len`、`target_off`、
`target_len`、`reason_off`、`reason_len`、`minor_version`、`http_status`、
`head_len`、`body_kind`、`body_len`、`header_count`。

错误码（9–13 的 `error_is_framing()` 为 true）：

| 常量 | 数值 | 含义 |
| --- | ---: | --- |
| `err_method` | 1 | method 不是 token + 单个 SP |
| `err_target` | 2 | target 为空/含非法字节/后接非单个 SP |
| `err_version` | 3 | 非 `HTTP/1.<digit>` |
| `err_status` | 4 | 状态码非 3 位数字或 reason 非法 |
| `err_newline` | 5 | 裸 LF/CR，行未以 CRLF 结束 |
| `err_header_name` | 6 | 头名空/非 tchar/冒号前空白/obs-fold |
| `err_header_value` | 7 | 头值含非法字节 |
| `err_too_many_headers` | 8 | 超过 `max_headers` |
| `err_content_length` | 9 | CL 非法/重复不一致/超长 |
| `err_transfer_encoding` | 10 | TE 非法、多行、chunked 缺失/重复/非最后 |
| `err_content_length_and_transfer_encoding` | 11 | CL 与 TE 同时出现 |
| `err_transfer_encoding_http10` | 12 | HTTP/1.0 带 TE |
| `err_host` | 13 | HTTP/1.1 缺 Host 或 Host 重复 |
| `err_chunked` | 14 | chunked body 畸形（解码器 status=2） |

`parse_request`/`parse_response` 默认 `max_headers=100`、`last_len=0`。
`parse_request_with` 的 `parse_options { last_len, max_headers }` 中，非零
`last_len` 是 verilith 兼容的增量恢复提示。

### Chunked 解码器

```anl
(import "../src/chunked.anl"
  (only chunked_new chunked_keeping_trailers chunked_decode
        chunked_decode_at chunked_free chunked_in_data))
(import "../src/model.anl" (only chunked_result))

(let dec (call chunked_new))                 ; 或 (call chunked_keeping_trailers)
(let body (bytes.new (const u64 8192)))      ; 紧凑字节缓冲
(let ok (bytes.append_str body encoded))     ; 或 append_range / append_u8
;; 在前 len 字节内原地解码：
(let r (call chunked_decode dec body len))
;; r.status: 0=More，1=Done，2=Invalid；r.out=解码字节数；
;; 解码结果在 [0, out)；Done 时 r.rest=其后未消费字节数
(let text (bytes.slice_to_string body (const u64 0) r.out))
(drop ok) (call chunked_free dec) (bytes.free body)
```

一次性的非重叠输入/输出区域解码可使用无状态偏移接口：

```anl
;; 从 buf[in_off..in_off+len] 解码到 buf[out_off..]（区域不重叠），每次调用为全新状态，
;; 消费 trailers（与 chunked_new 一致）
(let r2 (call chunked_decode_at body in_off len out_off))
;; r2.out = 解码字节数；Done 时 r2.rest = 其后未消费字节数
```

解码器在紧凑 `bytes` 字节缓冲前部原地解码，严格状态机与 verilith-http 22 个状态
一致，支持 chunk 扩展、trailers、64 位上溢拒绝与逐字节切分一致。用
`bytes.slice_to_string`/`bytes.as_string`（或 `bytes.get_u8`）读取解码结果；快速路径
使用 SIMD 解析 chunk 大小行并内联拷贝常见 256 字节负载，扩展、部分输入或不常见
语法回退到完整严格状态机。`chunked_keeping_trailers` 在 trailer 段起点停止
（pico `consume_trailer=0` 语义）。

### 增量 / 切分输入

1. `parse_request_with` + `last_len`：与 verilith `request_resume` 一致，只在新字节
   中出现 `CRLFCRLF` 时才真正解析。
2. `src/stream.anl`：`stream_new`、`stream_feed_request`、`stream_feed_response`、
   `stream_bytes`、`stream_free`；任意切分后最终判定与一次性解析一致。

### C ABI 共享库

`make lib` 使用 `anlangc build --cpu $(CPU) --shared` 构建
`build/libanhttp1.so`（`CPU ?= native`；可传 `CPU=baseline` 构建可移植版本）。
`src/capi.anl`（`(module anhttp1.capi)`）导出 108 个 `anhttp1_` 符号。完整流式
解析器（`anhttp1_stream_new`/`_free`/`_reset`、`_set_lenient_mask` 及全部 11 个
llhttp 9.5.0 `LENIENT_*` 标志设置器、`_set_limits`、`_set_skip_body`、
`_set_connect_request`、`_set_allow_extension_methods`、`_set_method`、`_feed`、
`_finish`、`_pause`、`_resume`、`_resume_after_upgrade`、标量/错误/名称访问器及
`anhttp1_stream_event_next` 或零拷贝批量 `anhttp1_stream_event_buffer` 事件，
以及直通借用的 `anhttp1_stream_new_direct`/`_feed_direct`/`_finish_direct` 入口）
支持完整请求/响应消息、body、chunked 数据/扩展/trailer、pipelining、EOF body、
Upgrade/CONNECT/WebSocket 与限制。旧版仅头部接口保留兼容：一次性
`anhttp1_parse_request` / `anhttp1_parse_response` result 句柄、可复用
`anhttp1_parser_*` 上下文、解析错误文本、一次性/增量 chunked 解码器。输入复制到
自有存储或按文档生命周期借用，输出写入调用方缓冲或借用事件 span。完整 API、
所有权、事件/body 借用 span、lenient flags、集成说明、线程/runtime 隔离与 C ABI
微基准见 [`docs/C_API.md`](docs/C_API.md)。

## 合规性

功能基准：**verilith-http 0.1.0 严格模式**；对拍基准：**llhttp 9.5.0 严格模式**。

- `tests/vectors.py`：117 条手工期望向量。
- `tests/logic_test.anl`：AnLang 单元断言（API、framing、chunked、SHA-256、直接流式模块 feed/事件流）。
- `tests/diff_test.py`：7117 条记录对拍 verilith-http；287 条权威对齐差异，
  0 条意外差异。
- `tests/split_test.py`：1233 个头流切分、2206 条 `last_len`、7110 组 chunked 切分。
- `tests/llhttp_diff.py` + `tests/llhttp/llhttp_oracle.c`：6700 条记录对拍
  llhttp 9.5.0：5854 条完全一致，**846 条白名单差异**，0 条意外差异。
- `tests/stream_diff.py` + `tests/llhttp/llhttp_stream_oracle.c`：完整流式解析器
  事件级对拍 llhttp 9.5.0：**7105 条整包记录完全一致**、**39 条全 lenient 标志
  矩阵一致**、**700 条随机 mask 样本一致**、**528 条切分归一化一致** + 13 条
  `split_error_span` 白名单，**0 条意外差异**。`tests/stream_api.py`：180 条 C
  ABI 检查 PASS（新增批量 `event_buffer` 与逐事件 `event_next` 在严格/lenient/
  chunked/upgrade/pipelined/error 及 4 KiB body 分片下的事件流一致性）；
  `tests/direct_diff.py`：同一批语料经直通/借用 ABI 对拍（7105/39/700/528，
  **0 条意外差异**）；`tests/direct_api.py`：725 条检查 PASS；`tests/capi_c_smoke.c`：89 条检查 PASS。

11 类已文档化的 llhttp-vs-RFC 白名单（计数与 RFC 条款详见
[`docs/COMPLIANCE.md`](docs/COMPLIANCE.md)）：

| 类别 | 数量 | llhttp 与 anhttp1/RFC 的差异 |
| --- | ---: | --- |
| `method_unknown` | 455 | llhttp 仅接受内置方法表；anhttp1 接受任意 tchar 扩展方法（RFC 9110 9.1） |
| `host_validation` | 147 | llhttp 不强制 Host 存在/唯一；anhttp1 强制（RFC 9112 3.2） |
| `request_line_whitespace` | 89 | llhttp 按空白切分并接受 HTTP/0.9；anhttp1 要求严格 ABNF（RFC 9112 3） |
| `te_http10` | 89 | llhttp 接受 HTTP/1.0 的 TE；anhttp1 拒绝（RFC 9112 6.1/6.3） |
| `leading_line_lenience` | 31 | llhttp 接受前导裸 LF/响应空行；anhttp1 只跳过 CRLF 空行（RFC 9112 2.2） |
| `version_strict` | 21 | llhttp 只接受 1.0/1.1；anhttp1 按 DIGIT.DIGIT（RFC 9112 2.3） |
| `version_extra_accept` | 7 | llhttp 接受 HTTP/2.0 与 HTTP/0.9；anhttp1 限制为 HTTP/1.x（RFC 9112 2.3） |
| `chunk_ext_bws` | 3 | llhttp 拒绝 chunk 扩展 BWS；anhttp1 接受语法允许的 BWS（RFC 9112 7.1.1） |
| `early_header_conflict` | 2 | llhttp 提前报 CL+TE；anhttp1 在头部束完成前报 Partial（RFC 9112 2.1） |
| `duplicate_cl` | 1 | llhttp 拒绝相同重复 CL；anhttp1 接受相同值（RFC 9112 6.3） |
| `te_empty_elements` | 1 | llhttp 拒绝 TE 空元素；anhttp1 按 RFC 忽略（RFC 9110 5.6.1.2） |

## 基准测试

完整协议、编译参数、原始数据、callgrind 指令级分析与限制说明见
[`docs/BENCHMARKS.md`](docs/BENCHMARKS.md)。摘要（中位 / 最小 ns/请求；`taskset -c 0`；
5 × 15 轮交替共 75 个样本，与 BENCHMARKS.md 同一轮测量更新）：

<!-- BENCH_TABLE_START -->
数值为 5 × 15 轮交替测量（每个工具/消息 75 个样本）的中位数 / 最小值 ns/请求，`taskset -c 0`；编译参数见 [docs/BENCHMARKS.md](docs/BENCHMARKS.md)。第八轮运行期间共享主机存在无关后台负载（load average 约 6–7）；严格未舍入中位数第二步为 7/7（`browser_req` 对 pico native 2.2340x、对 verilith 2.0840x；余量最窄的是 `post_cl` 对 pico native 2.0295x 与 `response_reason` 对 verilith 2.0463x；噪声说明与 callgrind 计数见 `docs/BENCHMARKS.md`）。

| 消息 | 字节 | pico -O3 ns | pico -O3 -march=native ns | verilith ns | anhttp1 --cpu native ns | anhttp1 --cpu baseline ns | anhttp1 MB/s | pico_native / anhttp1 | verilith / anhttp1 | 第一步 | 第二步 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| minimal_get | 37 | 30.2 / 25.9 | 36.5 / 31.5 | 50.8 / 43.6 | 12.1 / 10.4 | 49.9 / 43.9 | 3050.4 | 3.01x | 4.18x | 通过 | 通过 |
| browser_req | 1245 | 597.9 / 535.7 | 378.3 / 332.7 | 352.9 / 312.1 | 169.3 / 146.8 | 708.4 / 638.1 | 7352.6 | 2.23x | 2.08x | 通过 | 通过 |
| big_100_headers | 7572 | 3212.1 / 2955.7 | 2076.6 / 1838.0 | 1948.1 / 1701.5 | 944.0 / 831.4 | 4515.7 / 3993.7 | 8021.5 | 2.20x | 2.06x | 通过 | 通过 |
| post_cl | 1205 | 121.7 / 108.9 | 110.9 / 97.5 | 116.2 / 103.3 | 54.6 / 46.9 | 256.9 / 225.0 | 22061.0 | 2.03x | 2.13x | 通过 | 通过 |
| chunked_req | 4404 | 120.6 / 110.1 | 118.4 / 104.8 | 127.7 / 111.1 | 48.3 / 41.3 | 253.3 / 218.1 | 91160.7 | 2.45x | 2.64x | 通过 | 通过 |
| response_reason | 440 | 252.9 / 222.1 | 228.8 / 204.1 | 214.0 / 185.2 | 104.6 / 91.9 | 495.3 / 429.6 | 4207.3 | 2.19x | 2.05x | 通过 | 通过 |
| chunked_decode_4k | 4229 | 297.0 / 263.5 | 294.6 / 253.7 | 710.0 / 635.3 | 131.6 / 115.4 | 161.3 / 122.8 | 32132.9 | 2.24x | 5.39x | 通过 | 通过 |
严格未舍入中位数比值：`minimal_get` 3.0102x/4.1845x、`browser_req` 2.2340x/2.0840x、`big_100_headers` 2.1999x/2.0638x、`post_cl` 2.0295x/2.1278x、`chunked_req` 2.4515x/2.6433x、`response_reason` 2.1875x/2.0463x、`chunked_decode_4k` 2.2382x/5.3944x（pico native / verilith）。按严格中位数比较第二步为 7/7；该主机上样本最小值波动更大。
<!-- BENCH_TABLE_END -->

### 完整消息流式基准

`make bench-stream` 通过 `tests/bench/bench_stream.py` 对 12 个完整消息负载
（`minimal_get`、`browser_req`、`big_100_headers`、`post_cl`、`post_chunked`、
`chunked_decode_4k`、`response_reason`、`pipelined_10`、`upgrade_ws`、
`body_1m_stream`、`lenient_flags`、`error_early`）与 llhttp 9.5.0 做 3 遍 ×
15 轮交替测量（每个工具/消息 45 个样本，`taskset -c 0`）。本次记录的直通/
借用 ABI 运行（`AN_TOOL=anhttp1_stream_direct`，共享主机 load 约
6.6/6.6/6.8）中 **3/12 个负载达到 ≥2× 目标**：`browser_req` 2.93x、
`big_100_headers` 4.05x、`response_reason` 2.20x；其余 9 项为
0.64x–1.66x（`post_cl` 1.66x、`pipelined_10` 1.62x、`upgrade_ws` 1.58x、
`post_chunked` 1.55x、`chunked_decode_4k` 1.40x、`lenient_flags` 1.20x、
`minimal_get` 1.14x、`error_early` 0.86x、`body_1m_stream` 0.64x），
Callgrind Ir 比值为 0.72x–2.85x。此前批量事件缓冲 3×15 运行为 2/12。本轮
复用严格头行扫描器、内联直通热 helper、加入 64 位十六进制表短 chunk 尺寸解析、
`Content-Length` 数字原语与 `body_cl` 提前续传快路径；固定 harness/事件混合
开销使 `minimal_get`、`error_early`、`body_1m_stream` 的 Ir 已超过
llhttp/2 预算，详见 [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md)。完整表格、
Ir 表、`results/` 原始 JSON/CSV 与根因见该文档；上方旧版仅头部基准表保持不变。


## 文档

- [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md) — llhttp oracle 构建、白名单类别及 RFC 引用。
- [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) — 基准协议、完整结果、指令分析与原语缺口。
- [`docs/C_API.md`](docs/C_API.md) — C ABI 共享库 API、所有权、body/partial 语义、线程说明与微基准。
- [`CONTRIBUTING.md`](CONTRIBUTING.md)、[`GOVERNANCE.md`](GOVERNANCE.md)、
  [`SECURITY.md`](SECURITY.md)、[`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)、
  [`DISCLAIMER.md`](DISCLAIMER.md)、[`AGENTS.md`](AGENTS.md)、
  [`CHANGELOG.md`](CHANGELOG.md)、[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 当前状态

Pre-1.0，活跃开发中。解析、framing、chunked 解码与差分测试在 Linux x86_64 和
固定 AnLang 工具链快照上全部通过。第一步在 7/7 条基准消息上通过；第二步按严格
未舍入中位数比较为 7/7（`browser_req` 对 pico native 2.2340x、对 verilith
2.0840x；余量最窄的是 `post_cl` 对 pico native 2.0295x 与 `response_reason`
对 verilith 2.0463x；主机噪声影响绝对 ns 与样本最小值）。缺失的编译器原语与
测量说明见 `docs/BENCHMARKS.md`。

## License

[MIT](LICENSE) © 2026 zhuweiye。见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)：llhttp、picohttpparser 与
verilith-http 仅作为开发期参考/对拍工具，不随仓库分发。
