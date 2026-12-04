#!/usr/bin/env python3
"""Compatibility entry point; implementation lives in tools/search.py."""
import sys
from tools import search as implementation

if __name__ == '__main__':
    sys.exit(implementation.main())
else:
    sys.modules[__name__] = implementation
