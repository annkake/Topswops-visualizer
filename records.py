#!/usr/bin/env python3
"""Compatibility entry point; implementation lives in tools/records.py."""
import sys
from tools import records as implementation

if __name__ == '__main__':
    sys.exit(implementation.main())
else:
    sys.modules[__name__] = implementation
