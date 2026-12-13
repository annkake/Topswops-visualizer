CXX ?= g++
CXXFLAGS ?= -O3 -std=c++17 -Wall -Wextra -Wpedantic
BENCH_CXXFLAGS ?= -O3 -std=c++17 -DNDEBUG
BIN := work/bin
BENCH_BUILD := benchmark/build.py benchmark/common.py benchmark/legacy.py
LEGACY_BENCH := $(BIN)/legacy-f682990 $(BIN)/legacy-499c7f1
.PHONY: all benchmark research-bench test serve
all: $(BIN)/topswops $(BIN)/chain_seeds
$(BIN):
	mkdir -p $@
$(BIN)/topswops: solver/topswops.cpp solver/benchmark.hpp solver/comparison.hpp solver/terminal_chain.hpp | $(BIN)
	$(CXX) $(CXXFLAGS) $< -o $@
$(BIN)/chain_seeds: solver/chain_seeds.cpp | $(BIN)
	$(CXX) $(CXXFLAGS) $< -o $@
benchmark: $(BIN)/topswops-benchmark
$(BIN)/topswops-benchmark: solver/topswops.cpp solver/benchmark.hpp solver/comparison.hpp solver/terminal_chain.hpp $(BENCH_BUILD) | $(BIN)
	python3 benchmark/build.py $@ $(CXX) $(BENCH_CXXFLAGS)
research-bench: benchmark $(LEGACY_BENCH)
$(BIN)/n39-history-replay: research/n39_history_replay.cpp $(BIN)/topswops | $(BIN)
	$(CXX) $(CXXFLAGS) $< -o $@
$(LEGACY_BENCH): solver/benchmark.hpp benchmark/solvers/legacy.hpp $(BENCH_BUILD) | $(BIN)
	python3 benchmark/build.py $@ $(CXX) $(BENCH_CXXFLAGS)
$(BIN)/test-forward-bound: tests/forward_bound.cpp $(BIN)/topswops | $(BIN)
	$(CXX) $(CXXFLAGS) $< -o $@
test: $(BIN)/topswops $(BIN)/test-forward-bound
	$(BIN)/test-forward-bound
	npm test
	python3 -m unittest discover -s tests -p 'test_*.py'
serve:
	python3 -m http.server 8000 --bind 127.0.0.1
