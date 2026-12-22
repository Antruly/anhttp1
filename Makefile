ANLANGC ?= /home/zwy/projects/anhttp1-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp1-refs/toolchain/std
ANLANG_INCLUDE_PATH := $(ANLANG_STD)
ANLANG_CLANG ?= $(CURDIR)/scripts/clang_o3.sh
CC ?= clang
PICO_CFLAGS ?= -O3
PICO_NATIVE_CFLAGS ?= -O3 -march=native
PICO_DIR ?= /home/zwy/projects/anhttp1-refs/picohttpparser
LLHTTP_DIR ?= /home/zwy/projects/anhttp1-refs/llhttp/gen
CARGO ?= cargo
export ANLANG_INCLUDE_PATH ANLANG_CLANG

BUILD := build

LIBSRC := src/capi.anl src/model.anl src/api.anl src/parse.anl src/scan.anl src/chunked.anl src/hdefs.anl src/hparse.anl src/http1.anl
.PHONY: all build build-diff build-bench build-bench-stream check fmt test diff-test split-test llhttp-oracle llhttp-diff stream-oracle stream-test bench bench-stream lib capi-smoke capi-test bench-capi clean

all: build

prepare:
	@mkdir -p $(BUILD)

CPU ?= native

build: prepare
	$(ANLANGC) build --cpu $(CPU) src/main.anl -o $(BUILD)/anhttp1
	$(ANLANGC) build --cpu $(CPU) tests/logic_test.anl -o $(BUILD)/logic_test

build-baseline: prepare
	$(ANLANGC) build --cpu baseline src/main.anl -o $(BUILD)/anhttp1_baseline
	$(ANLANGC) build --cpu baseline tests/bench/bench_anhttp1.anl -o $(BUILD)/bench_anhttp1_baseline

build-diff: prepare
	CARGO_TARGET_DIR=$(CURDIR)/$(BUILD)/cargo-diff $(CARGO) build --release --offline \
	  --manifest-path tests/diff/Cargo.toml

llhttp-oracle: prepare
	@if [ -f "$(LLHTTP_DIR)/src/llhttp.c" ]; then \
	  $(CC) -O2 -I$(LLHTTP_DIR)/include tests/llhttp/llhttp_oracle.c \
	    $(LLHTTP_DIR)/src/llhttp.c $(LLHTTP_DIR)/src/api.c \
	    $(LLHTTP_DIR)/src/http.c -o $(BUILD)/llhttp_oracle; \
	else echo "llhttp-oracle: skipped (sources not found at $(LLHTTP_DIR))"; fi

llhttp-diff: build llhttp-oracle
	@if [ -x $(BUILD)/llhttp_oracle ]; then \
	  python3 tests/llhttp_diff.py; \
	else echo "llhttp-diff: skipped (llhttp oracle unavailable)"; fi

stream-oracle: build lib
	@if [ -f "$(LLHTTP_DIR)/src/llhttp.c" ]; then \
	  $(CC) -O2 -I$(LLHTTP_DIR)/include tests/llhttp/llhttp_stream_oracle.c \
	    $(LLHTTP_DIR)/src/llhttp.c $(LLHTTP_DIR)/src/api.c \
	    $(LLHTTP_DIR)/src/http.c -o $(BUILD)/llhttp_stream_oracle; \
	else echo "stream-oracle: skipped (llhttp sources not found at $(LLHTTP_DIR))"; fi
	$(CC) -std=c11 -O2 -Iinclude tests/stream_trace.c \
	  -L$(BUILD) -lanhttp1 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/stream_trace

stream-test: stream-oracle
	python3 tests/stream_diff.py
	python3 tests/stream_api.py
	python3 tests/direct_diff.py
	python3 tests/direct_api.py

build-bench: prepare
	$(CC) $(PICO_CFLAGS) -I$(PICO_DIR) tests/bench/bench_pico.c $(PICO_DIR)/picohttpparser.c -o $(BUILD)/bench_pico
	$(CC) $(PICO_NATIVE_CFLAGS) -I$(PICO_DIR) tests/bench/bench_pico.c $(PICO_DIR)/picohttpparser.c -o $(BUILD)/bench_pico_native
	CARGO_TARGET_DIR=$(CURDIR)/$(BUILD)/cargo-bench RUSTFLAGS="-C target-cpu=native" $(CARGO) build --release --offline \
	  --manifest-path tests/bench/Cargo.toml
	$(ANLANGC) build --cpu native tests/bench/bench_anhttp1.anl -o $(BUILD)/bench_anhttp1
	$(ANLANGC) build --cpu baseline tests/bench/bench_anhttp1.anl -o $(BUILD)/bench_anhttp1_baseline

check:
	$(ANLANGC) check src/main.anl
	$(ANLANGC) check src/capi.anl
	$(ANLANGC) check tests/logic_test.anl
	$(ANLANGC) check tests/bench/bench_anhttp1.anl
	$(ANLANGC) check tests/bench/bench_capi_direct.anl

lib: $(BUILD)/libanhttp1.so

$(BUILD)/libanhttp1.so: $(LIBSRC) include/anhttp1.h | prepare
	$(ANLANGC) build --cpu $(CPU) --shared src/capi.anl -o $@

capi-smoke: lib
	python3 tests/capi_smoke.py

capi-test: capi-smoke
	@if command -v $(CC) >/dev/null 2>&1; then \
		$(CC) -std=c11 -O2 -Wall -Wextra -Werror -Iinclude tests/capi_c_smoke.c \
			-L$(BUILD) -lanhttp1 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/capi_c_smoke && \
		./$(BUILD)/capi_c_smoke; \
	else \
		echo "capi-test: C compiler '$(CC)' not found; skipped C smoke"; \
	fi

bench-capi: lib prepare
	@if [ -f "$(LLHTTP_DIR)/src/llhttp.c" ]; then \
		$(CC) -O3 -g -Iinclude -I$(LLHTTP_DIR)/include tests/bench/bench_capi.c \
			$(LLHTTP_DIR)/src/llhttp.c $(LLHTTP_DIR)/src/api.c $(LLHTTP_DIR)/src/http.c \
			-L$(BUILD) -lanhttp1 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/bench_capi && \
		$(ANLANGC) build --cpu $(CPU) tests/bench/bench_capi_direct.anl \
			-o $(BUILD)/bench_capi_direct && \
		python3 tests/bench/messages.py tests/bench/messages.bin && \
		python3 tests/bench/bench_capi.py; \
	else \
		echo "bench-capi: skipped (llhttp sources not found at $(LLHTTP_DIR))"; \
	fi

fmt: prepare
	@for f in src/*.anl tests/*.anl tests/bench/*.anl; do \
	  $(ANLANGC) fmt "$$f" "$(BUILD)/fmt_$$(basename $$f)" || exit 1; \
	done

test: build build-diff llhttp-oracle
	./tests/run_tests.sh

diff-test: build-diff llhttp-oracle
	./tests/diff_test.sh

split-test: build-diff
	./tests/split_test.sh

bench-stream: build-bench-stream
	@if [ -x $(BUILD)/bench_stream ]; then \
		python3 tests/bench/stream_messages.py tests/bench/stream_messages.bin && \
		python3 tests/bench/bench_stream.py; \
	else \
		echo "bench-stream: skipped (llhttp sources not found at $(LLHTTP_DIR))"; \
	fi

build-bench-stream: lib prepare
	@if [ -f "$(LLHTTP_DIR)/src/llhttp.c" ]; then \
		$(CC) -O3 -g -Iinclude -I$(LLHTTP_DIR)/include tests/bench/bench_stream.c \
			$(LLHTTP_DIR)/src/llhttp.c $(LLHTTP_DIR)/src/api.c $(LLHTTP_DIR)/src/http.c \
			-L$(BUILD) -lanhttp1 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/bench_stream; \
	else \
		echo "build-bench-stream: skipped (llhttp sources not found at $(LLHTTP_DIR))"; \
	fi

bench: build build-diff build-bench
	./tests/bench/run_bench.sh

clean:
	rm -rf $(BUILD) target tests/diff/target tests/bench/target
