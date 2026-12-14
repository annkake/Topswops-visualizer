"""Render the record campaign report as an interactive, local HTML page."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

from benchmark.common import atomic_text

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "web/record-dashboard.html"
DEFAULT = ROOT / "work/record-18h"
INTERVAL = 10
# The previous viewer can keep polling while an older watcher is still running.
DATA_FILE = "dashboard-data-v2.js"
METHOD_FIELDS = (
    "method", "distinct_updated_sizes", "gain", "seconds", "trials", "hits",
    "cpu_seconds", "peak_rss_kib", "depth_hits", "proof_nodes", "proof_hits",
)


def snapshot(directory):
    # The campaign atomically replaces report.json. fstat after opening keeps
    # the timestamp paired with the same version as the JSON we actually read.
    with (directory / "report.json").open(encoding="utf-8") as stream:
        updated = datetime.fromtimestamp(os.fstat(stream.fileno()).st_mtime, timezone.utc)
        report = json.load(stream)
    return {
        "updated_at": updated.isoformat(),
        **{key: report[key] for key in ("elapsed_s", "remaining_s", "phase", "mode", "rows")},
        "methods": [{key: method[key] for key in METHOD_FIELDS if key in method}
                    for method in report.get("methods", [])],
        "recent_updates": report.get("recent_updates", [])[-8:][::-1],
    }


def javascript(data):
    # The same payload is also embedded in a script element in the offline page.
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def render(directory, watch=False):
    data = snapshot(directory)
    page = directory / "dashboard.html"
    template = TEMPLATE.read_text(encoding="utf-8")
    html = template.replace("__DASHBOARD_SNAPSHOT__", javascript(data))

    def write_data(current):
        payload = "window.updateRecordDashboard(" + javascript(current) + ");\n"
        atomic_text(directory / DATA_FILE, lambda stream: stream.write(payload))

    write_data(data)
    atomic_text(page, lambda stream: stream.write(html))
    print(page, flush=True)
    if not watch:
        return
    while data["mode"] != "finished":
        time.sleep(INTERVAL)
        try:
            current = snapshot(directory)
        except (OSError, ValueError) as error:
            print(f"report.json: {error}", file=sys.stderr)
            continue
        if current["updated_at"] != data["updated_at"]:
            data = current
            write_data(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT, help="campaign directory containing report.json")
    parser.add_argument("--watch", action="store_true", help="update the page's local data every 10 seconds")
    args = parser.parse_args()
    try:
        render(args.out.resolve(), args.watch)
    except KeyboardInterrupt:
        return 0
    except (OSError, KeyError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
