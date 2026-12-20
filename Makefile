ANLANGC ?= /home/zwy/projects/anhttp1-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp1-refs/toolchain/std
ANLANG_INCLUDE_PATH := $(ANLANG_STD)
export ANLANG_INCLUDE_PATH

BUILD := build

.PHONY: all build check fmt test diff-test split-test bench clean

all: build

$(BUILD):
	@mkdir -p $(BUILD)

build: $(BUILD)
	$(ANLANGC) build src/main.anl -o $(BUILD)/anhttp1

check:
	$(ANLANGC) check src/main.anl
	$(ANLANGC) check tests/logic_test.anl

fmt:
	$(ANLANGC) fmt -w src/main.anl

test: build
	./tests/run_tests.sh

diff-test:
	./tests/diff_test.sh

split-test:
	./tests/split_test.sh

bench:
	./tests/bench/run_bench.sh

clean:
	rm -rf $(BUILD) target tests/diff/target
