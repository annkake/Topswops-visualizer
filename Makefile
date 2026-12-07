CXX ?= g++
CXXFLAGS ?= -O3 -std=c++17 -Wall -Wextra -Wpedantic
BIN := work/bin
.PHONY: all test serve
all: $(BIN)/topswops $(BIN)/chain_seeds
$(BIN):
	mkdir -p $@
$(BIN)/topswops: solver/topswops.cpp | $(BIN)
	$(CXX) $(CXXFLAGS) $< -o $@
$(BIN)/chain_seeds: solver/chain_seeds.cpp | $(BIN)
	$(CXX) $(CXXFLAGS) $< -o $@
test: $(BIN)/topswops
	npm test
	python3 -m unittest discover -s tests -p 'test_*.py'
serve:
	python3 -m http.server 8000 --bind 127.0.0.1
