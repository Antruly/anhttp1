# anhttp1 基准报告

## 环境与编译选项

- 机器：Intel(R) Core(TM) Ultra 5 125H（Linux 6.14.0-37-generic x86_64）
- rustc：1.100.0 (0ef1bc386 2026-11-09)，cargo 1.100.0
- clang：Ubuntu clang 18.1.3 (1ubuntu1)
- AnLang 工具链快照：`/home/zwy/projects/anhttp1-refs/toolchain/anlangc`
- 编译选项：
  - `bench_pico.c`：`clang -O3 -march=native ... picohttpparser.c`
  - `bench_verilith.rs`：`cargo build --release --offline` 且
    `RUSTFLAGS="-C target-cpu=native"`（`opt-level = 3`，path 依赖
    `verilith-http 0.1.0`）
  - `bench_anhttp1.anl`：`anlangc build`，通过 `ANLANG_CLANG=scripts/clang_o3.sh`
    把默认 `-O2` 替换为 `-O3 -march=native`

## 消息集

`tests/bench/messages.py` 生成统一二进制 bundle：

| 名称 | 类型 | 字节数 | 说明 |
| --- | --- | ---: | --- |
| `minimal_get` | 请求 | 37 | `GET / HTTP/1.1` + Host |
| `browser_req` | 请求 | 1245 | 典型浏览器请求，16 个头 |
| `big_100_headers` | 请求 | 7572 | 100 个头（Host + 99 × `X-Header-NNN`） |
| `post_cl` | 请求 | 1205 | POST + Content-Length: 1024（含 1KB body） |
| `chunked_req` | 请求 | 4404 | POST + TE chunked + 4KB chunked body |
| `response_reason` | 响应 | 440 | `HTTP/1.1 200 OK` + 12 个头 |
| `chunked_decode_4k` | chunked 解码 | 4229 | 16 × 256B chunks + trailer |

## 测量协议

- `taskset -c 0` 绑定到 0 号核。
- 每个基准程序内部：每条消息先 warmup 2000 次；重复次数：
  minimal_get 200000，其余头部解析 100000，chunked 解码 20000。
  头部解析复用 headers 数组/vec；chunked 解码每次重置解码器并复制原始输入到工作
  缓冲（pico `memcpy`、verilith `copy_from_slice`、anhttp1
  `vec.clear_u32 + vec.append_str_u32`，三者都计入基准时间，与 verilith README
  的“包含保持输入所需的拷贝”口径一致）。
- 外层 `tests/bench/run_bench.py` 以交替顺序（A/B/C 与 C/B/A 交替）执行 **15**
  轮，每条消息每轮取 15 个 `ns/iter` 的**中位数**；`ns/req` = 中位数，
  MB/s = `bytes / ns_req * 1000`。

## 结果（15 轮中位数）

| 消息 | 字节 | pico ns | verilith ns | anhttp1 ns | anhttp1 MB/s | pico/anhttp1 | verilith/anhttp1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| minimal_get | 37 | 27.4 | 38.9 | 26.5 | 1397.5 | 1.03x | 1.47x |
| browser_req | 1245 | 289.8 | 266.6 | 242.1 | 5142.5 | 1.20x | 1.10x |
| big_100_headers | 7572 | 1599.7 | 1480.1 | 1253.6 | 6040.0 | 1.28x | 1.18x |
| post_cl | 1205 | 83.9 | 89.7 | 81.3 | 14820.9 | 1.03x | 1.10x |
| chunked_req | 4404 | 90.7 | 96.6 | 101.4 | 43423.6 | 0.89x | 0.95x |
| response_reason | 440 | 176.5 | 162.0 | 166.6 | 2640.7 | 1.06x | 0.97x |
| chunked_decode_4k | 4229 | 225.4 | 540.1 | 3246.9 | 1302.5 | 0.07x | 0.17x |

（两处 verilith/pico 口径：pico 不判定 body framing / Host；verilith 的
`parse_request` 同时给出 framing。anhttp1 的解析 API 与 verilith 对齐，包含
framing 判定。）

## 瓶颈分析（callgrind 指令级）

- **头部解析 instruction count**：`browser_req` 约 **3036 instructions/parse**
  （58 个 16B 值扫描块 + 16 个头部）；`big_100_headers` 约 **16k instructions/
  parse**（396 个值扫描块 + 100 个头部）。`callgrind` 热区：
  - `scan_value` 内层循环每 16B 约 10–11 条指令：`simd.load_str16` +
    `mask_value_bad`（`lt x,32` 展开为 `vpminub+vpcmpeqb`、`eq x,9`、
    `vpandn`、`eq x,127`、`vpor`、`vpmovmskb`、`test/je`、指针递增与边界比较）。
    pico 用 SSE4.2 `pcmpestri` 一条指令同时完成 16B 范围查找与索引定位
    （见 picohttpparser.c `findchar_fast`）；verilith 用 SSE2 比较但 Rust 侧
    代码生成把多个 mask 计算融合得更好。
  - 每个头部固定开销约 100–130 条指令：SIMD token 分类（`mask_token_fast_bad`
    12 条向量指令，因为无 `pcmpestri`/`pshufb` 查表）、头名/值 span 计算、
    OWS 跳过/裁剪、Host/CL/TE 折叠、`vec.append_u32_4` 4 次存储。
  - 我们的一遍多用途方案（一次 16B load 同时得到值 class mask，token mask 的
    `ctz` 直接给出冒号位置并省去独立冒号扫描）使 browser/big 略快于 pico
    （1.20× / 1.28×），但缺少 `pcmpestri`/shuffle 是达到 2× 的根本障碍。
- **chunked 解码**：`std.vec` 每字节占一个 u32 单元，`vec.get_u32/set_u32`
  每次调用带句柄解引用和 bounds 检查；`copy_within_vec` 3 路展开后约
  10.8 instr/byte，4KB 数据 + 头部状态机约 70k instructions/iter（单纯
  `append_str_u32` 装入 buff 约 4.4k instr/iter）。C/Rust 直接在 `u8` 数组上
  `memmove` 只需一条或少数向量搬移。要达到同等速度需要 `vec` 字节视图 /
  `copy_within` 或可变 bytes 缓冲原语。
- **小消息**（minimal_get 26.5ns）中，固定开销是请求行 SIMD 扫描（method/target/
  version/CRLF）与单个头部的解析 + vec 写入；比 verilith 快 1.47×，与 pico
  基本持平（1.03×）。

## 需要的编译器原语（按收益排序）

1. `simd.u8x32`：`load_str32`、`splat_u8_32`、`eq/lt/gt/and/or/xor/not`、
   `movemask32`（LLVM `<32 x i8>`，AVX2；见 README §7）。预期值扫描循环：
   `vmovdqu ymm0, [p]; vpminub ymm1, ymm0, [31]; vpcmpeqb ymm1, ymm1, ymm0; ...;
   vpmovmskb eax, ymm; test; jne` 将每字节成本减半。
2. `simd.shuffle_u8(x, table)`（`pshufb`）或 `pcmpestri` 包装：16B 一次性分类
   tchar/value，替代 8–12 条向量比较；这是 pico 的关键指令，也是 2× 目标的
   必要条件。
3. `simd.le/ge/min/max` 或单指令无符号范围比较：避免 `lt` 展开成两条指令。
4. `vec.copy_within_u32` / `vec.as_slice_u32` / 可变 `bytes` 缓冲：chunked 原地
   解码需要；以及 `vec.get_u32_2/4` 批量读取。
5. 编译选项透传：`anlangc build --target-cpu native` 或 `--cflags`，以及给
   LLVM IR 增加 `alwaysinline`/边界的更细控制（当前 safe load 的慢路径调用
   仍会引入寄存器压力）。

## 复现

```sh
make bench                     # 15 轮交替中位数
ROUNDS=31 ./tests/bench/run_bench.sh
```

脚本默认使用 `tests/bench/messages.bin`；每次输出 JSON 与 Markdown 表。
