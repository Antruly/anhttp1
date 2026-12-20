ANLANGC ?= /home/zwy/projects/anhttp1-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp1-refs/toolchain/std
ANLANG_INCLUDE_PATH := $(ANLANG_STD)
ANLANG_CLANG ?= $(CURDIR)/scripts/clang_o3.sh
CC ?= clang
CFLAGS ?= -O3 -march=native
PICO_DIR ?= /home/zwy/projects/anhttp1-refs/picohttpparser
CARGO ?= cargo
export ANLANG_INCLUDE_PATH ANLANG_CLANG

BUILD := build

.PHONY: all build build-diff build-bench check fmt test diff-test split-test bench clean

all: build

prepare:
	@mkdir -p $(BUILD)

build: prepare
	$(ANLANGC) build src/main.anl -o $(BUILD)/anhttp1
	$(ANLANGC) build tests/logic_test.anl -o $(BUILD)/logic_test

build-diff: prepare
	CARGO_TARGET_DIR=$(CURDIR)/$(BUILD)/cargo-diff $(CARGO) build --release --offline \
	  --manifest-path tests/diff/Cargo.toml

build-bench: prepare
	$(CC) $(CFLAGS) -I$(PICO_DIR) tests/bench/bench_pico.c $(PICO_DIR)/picohttpparser.c -o $(BUILD)/bench_pico
	CARGO_TARGET_DIR=$(CURDIR)/$(BUILD)/cargo-bench RUSTFLAGS="-C target-cpu=native" $(CARGO) build --release --offline \
	  --manifest-path tests/bench/Cargo.toml
	$(ANLANGC) build tests/bench/bench_anhttp1.anl -o $(BUILD)/bench_anhttp1

check:
	$(ANLANGC) check src/main.anl
	$(ANLANGC) check tests/logic_test.anl
	$(ANLANGC) check tests/bench/bench_anhttp1.anl

fmt: prepare
	@for f in src/*.anl tests/*.anl tests/bench/*.anl; do \
	  $(ANLANGC) fmt "$$f" "$(BUILD)/fmt_$$(basename $$f)" || exit 1; \
	done

test: build build-diff
	./tests/run_tests.sh

diff-test: build-diff
	./tests/diff_test.sh

split-test: build-diff
	./tests/split_test.sh

bench: build build-diff build-bench
	./tests/bench/run_bench.sh

clean:
	rm -rf $(BUILD) target tests/diff/target tests/bench/target
