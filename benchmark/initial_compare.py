"""Build and run the Topswops initial comparison at two time budgets."""

import argparse
import csv
import sys
from pathlib import Path
import subprocess

from .analyze import label, paired_comparison, report_style, table
from .benchmark import ROOT
from .common import atomic_text, integer, read_json, write_json


VARIANTS = ROOT / "benchmark/configs/initial_experiments.json"


def compare(output, budgets, preset, master_seed, report_only=False):
    if not report_only:
        subprocess.run(["make", "research-bench"], cwd=ROOT, check=True)
    records = []
    ablations = []
    failed = False
    for budget in budgets:
        run = output / f"{budget}ms"
        if not report_only:
            result = subprocess.run([
                sys.executable, "-m", "benchmark.benchmark", "--preset", preset, "--master-seed", str(master_seed),
                "--time-limit-ms", str(budget), "--variants", str(VARIANTS), "--out", str(run), "--resume",
            ], cwd=ROOT)
            if result.returncode not in (0, 1):
                raise subprocess.CalledProcessError(result.returncode, result.args)
            failed |= result.returncode == 1
        subprocess.run([sys.executable, "-m", "benchmark.analyze", "--run", str(run), "--baseline", "baseline"],
                       cwd=ROOT, check=True)
        summary = read_json(run / "summary.json")
        analysis = read_json(run / "analysis.json")
        forward = [row for row in summary["trials"] if row["variant"] == "forward"]
        forward_led = [row for row in summary["trials"] if row["variant"] == "forward-led"]
        ablations.append({"time_ms": budget, **paired_comparison(forward, forward_led)})
        for name, variant in summary["variants"].items():
            paired = analysis["comparisons"].get(name, {})
            interval = paired.get("ci95_percent") or [None, None]
            pairs = paired.get("pairs")
            records.append({
                "time_ms": budget, "variant": name, "ok": variant["status_counts"].get("ok", 0),
                "total": variant["total"], "mean_log1p": variant["mean_log1p_by_n_equal_weight"],
                "paired_improvement_percent": paired.get("improvement_percent"),
                "ci95_low": interval[0], "ci95_high": interval[1], "wins": paired.get("wins"),
                "ties": paired.get("ties"), "losses": paired.get("losses"),
                "win_rate": paired["wins"] / pairs if pairs else None,
            })
    write_json(output / "comparison.json", records)
    write_json(output / "ablation.json", ablations)

    def write_csv(file):
        writer = csv.DictWriter(file, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)

    atomic_text(output / "comparison.csv", write_csv)
    panels = []
    for budget in budgets:
        ranked = sorted((row for row in records if row["time_ms"] == budget),
                        key=lambda row: (row["mean_log1p"] is None, -(row["mean_log1p"] or 0)))
        rows = [(row["variant"], f"{row['ok']}/{row['total']}", label(row["mean_log1p"]),
                 label(row["paired_improvement_percent"]),
                 f"{label(row['ci95_low'])} ～ {label(row['ci95_high'])}",
                 "/".join(str(row[k]) if row[k] is not None else "—" for k in ("wins", "ties", "losses")),
                 label(100 * row["win_rate"], 1) if row["win_rate"] is not None else "—")
                for row in ranked]
        comparison = table(("設定", "成功/全件", "平均 log1p", "改善率 (%)", "95% CI (%)", "勝/引分/負", "勝率 (%)"), rows)
        panels.append(f'<section class="budget-panel" id="budget-{budget}"><header><h2>{budget:,} ms / ケース</h2>'
                      f'<a href="{budget}ms/report.html">スコア推移と詳細</a></header>{comparison}</section>')
    links = "".join(f'<a href="#budget-{budget}">{budget:,} ms</a>' for budget in budgets)
    ablation_rows = [
        (row["time_ms"], row["pairs"], label(row["improvement_percent"]),
         " ～ ".join(label(value) for value in (row["ci95_percent"] or (None, None))),
         f"{row['wins']}/{row['ties']}/{row['losses']}", len(row["missing_pairs"]))
        for row in ablations
    ]
    report = f"""<!doctype html>
<html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Topswops 初期比較</title>
<style>{report_style()}</style>
<main><header class="report-header"><h1>Topswops 初期比較</h1>
<p>基準は現行 hybrid（ビーム幅1,000）。改善率は対応ペアの 1+スコアの幾何平均比に基づきます。</p></header>
<nav class="budget-nav" aria-label="時間予算">{links}</nav>
{"".join(panels)}
<h2>逆向き DFS 追加の効果</h2>
<p>前向き DFS 単独を基準に、8ラウンドに1回を逆向き DFS に替えた候補を比較します。</p>
{table(("予算 (ms)", "ペア数", "改善率 (%)", "95% CI (%)", "勝/引分/負", "欠損ペア"), ablation_rows)}
</main></html>
"""
    atomic_text(output / "index.html", lambda file: file.write(report))
    print(output / "index.html")
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help="check all binaries with the smoke N list")
    parser.add_argument("--time-ms", type=int, nargs="+", help="time budgets in milliseconds")
    parser.add_argument("--preset", choices=("tune", "validation"), default="tune")
    parser.add_argument("--master-seed", type=int, default=1)
    parser.add_argument("--report-only", action="store_true", help="regenerate reports from existing results")
    args = parser.parse_args()
    if args.smoke and args.preset != "tune":
        parser.error("--smoke selects its own case list")
    if args.report_only and not args.time_ms:
        budgets = sorted(int(path.name[:-2]) for path in args.out.glob("*ms")
                         if path.name[:-2].isdigit() and (path / "summary.json").is_file())
        if not budgets:
            parser.error("--report-only needs one or more completed run directories")
    else:
        budgets = args.time_ms or ([5, 15] if args.smoke else [250, 1000])
    try:
        integer(args.master_seed, "master seed")
        for budget in budgets:
            integer(budget, "time budget", 1)
        if len(set(budgets)) != len(budgets):
            raise ValueError("time budgets must be unique")
        return compare(args.out.resolve(), budgets, "smoke" if args.smoke else args.preset, args.master_seed, args.report_only)
    except subprocess.CalledProcessError as error:
        parser.exit(error.returncode, f"error: stage exited with code {error.returncode}\n")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
