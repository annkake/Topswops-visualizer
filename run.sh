#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# 日本時間の翌08:00まで。07:55に終了処理へ移る。
exec python3 -u - <<'PY'
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import os
import signal
import subprocess
import time

zone = ZoneInfo("Asia/Tokyo")
now = datetime.now(zone)
deadline = (now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0).timestamp()
stop_at = deadline - 300
hard_stop = deadline - 30
logs = Path("work/logs")
logs.mkdir(parents=True, exist_ok=True)
status = logs / "current.txt"
child = None
stopping = False

def report(message):
    text = f"[{datetime.now(zone):%m/%d %H:%M:%S}] {message}"
    print(text, flush=True)
    temporary = status.with_suffix(".tmp")
    temporary.write_text(text + "\n")
    temporary.replace(status)

def descendants(pid):
    children = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            children.setdefault(int(fields[1]), []).append(int(entry.name))
        except (OSError, ValueError, IndexError):
            continue
    result = [pid]
    for parent in result:
        result.extend(children.get(parent, []))
    return result

def send(pids, sig):
    for pid in reversed(pids):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass

def interrupt(signum, frame):
    global stopping
    stopping = True

signal.signal(signal.SIGINT, interrupt)
signal.signal(signal.SIGTERM, interrupt)

def run(command, label, logfile):
    global child, stopping
    report(f"開始 {label} / 終了期限 {datetime.fromtimestamp(deadline, zone):%m/%d %H:%M}")
    with logfile.open("a") as output:
        child = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        interrupted = None
        tracked = []
        last_report = 0
        while child.poll() is None:
            current = time.time()
            if current >= stop_at:
                stopping = True
            if stopping and interrupted is None:
                tracked = descendants(child.pid)
                report(f"終了処理 {label}")
                send(tracked, signal.SIGINT)
                interrupted = current
            if interrupted is not None and (current >= hard_stop or current - interrupted >= 120):
                send(list(set(tracked + descendants(child.pid))), signal.SIGKILL)
                child.wait()
                report(f"時間制限で終了 {label} / ログ {logfile} / 再開前に残ったロックを確認")
                return False
            if current - last_report >= 60:
                names = []
                for pid in descendants(child.pid):
                    try:
                        names.append(Path(f"/proc/{pid}/comm").read_text().strip())
                    except OSError:
                        pass
                stage = "結合探索" if "chain_seeds" in names else "探索・検証"
                report(f"実行中 {label} / {stage} / ログ {logfile}")
                last_report = current
            time.sleep(1)
        code = child.returncode
        child = None
    report(f"終了 {label} / 終了コード {code}")
    if code and not stopping:
        raise SystemExit(code)
    return not stopping

report("翌08:00までの探索を準備")
if not run(["make", "-j2"], "ビルド", logs / "build.log"):
    raise SystemExit(0)
for seed in (17, 43, 97):
    for n in range(22, 129):
        if stopping or time.time() >= stop_at:
            stopping = True
            break
        command = ["python3", "-u", "search.py", str(n),
                   "--seed", str(seed), "--rounds", "160",
                   "--beam-width", "10000", "--nodes", "30000", "--wide-chain"]
        if n <= 72:
            command.append("--interval-swaps")
        if not run(command, f"N={n} seed={seed}", logs / f"N{n}-seed{seed}.log"):
            break
    if stopping:
        break
report("今回の探索を終了。保存済みの記録は records.tsv、進捗は work/logs に収録")
PY
