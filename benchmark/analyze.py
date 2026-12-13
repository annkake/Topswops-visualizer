"""Compare verified benchmark runs and generate a self-contained HTML report."""

import argparse
from bisect import bisect_right
from collections import defaultdict
from html import escape
import json
import math
from pathlib import Path
import random
import statistics

if __package__:
    from .common import atomic_text, read_json, write_json
    from .results import partition, percentile
else:
    from common import atomic_text, read_json, write_json
    from results import partition, percentile


MAXIMA = (0, 0, 1, 2, 4, 7, 10, 16, 22, 30, 38, 51, 65, 80, 101, 113, 139, 159, 191, 221, 249, 282)
PRACTICAL_PERCENT = 1.0


def case_key(row):
    return row["n"], row["repeat_id"], row["seed"]


def auc(history, axis, budget):
    area = 0.0
    last = 0
    score = history[0]["score"]
    for event in history[1:]:
        point = min(budget, event[axis])
        area += (point - last) * math.log1p(score)
        last, score = point, event["score"]
        if point == budget:
            break
    if not budget:
        return math.log1p(history[0]["score"])
    return (area + (budget - last) * math.log1p(score)) / budget


def paired_comparison(base, other, draws=10000, seed=1):
    baseline = {case_key(row): row for row in base}
    candidate = {case_key(row): row for row in other}
    grouped = defaultdict(list)
    missing = []
    win = tie = loss = 0
    for key in sorted(baseline.keys() | candidate.keys()):
        n, repeat, case_seed = key
        if n <= 4:
            continue
        a, b = baseline.get(key), candidate.get(key)
        status_a, status_b = (row["status"] if row else "missing" for row in (a, b))
        if status_a != "ok" or status_b != "ok":
            missing.append({"n": n, "repeat_id": repeat, "seed": case_seed, "baseline": status_a,
                            "candidate": status_b, "baseline_reason": a.get("failure_reason") if a else None,
                            "candidate_reason": b.get("failure_reason") if b else None})
            continue
        a_score, b_score = (row["metrics"]["best_score"] for row in (a, b))
        grouped[n].append((a_score, b_score))
        win += b_score > a_score
        tie += b_score == a_score
        loss += b_score < a_score

    per_n = {}
    rng = random.Random(seed)
    combined_draws = [0.0] * draws
    actual = []
    for n, scores in sorted(grouped.items()):
        log_diffs = [math.log1p(b) - math.log1p(a) for a, b in scores]
        raw_diffs = [b - a for a, b in scores]
        population = range(len(scores))
        log_mean = statistics.mean(log_diffs)
        actual.append(log_mean)
        raw_draws = []
        for index in range(draws):
            sampled = rng.choices(population, k=len(scores))
            combined_draws[index] += sum(log_diffs[i] for i in sampled) / len(scores)
            raw_draws.append(sum(raw_diffs[i] for i in sampled) / len(scores))
        max_a, max_b = [max(side) for side in zip(*scores)]
        per_n[str(n)] = {
            "pairs": len(scores), "mean_raw_difference": statistics.mean(raw_diffs),
            "raw_ci95": [percentile(raw_draws, p) for p in (0.025, 0.975)],
            "baseline_max": max_a, "candidate_max": max_b, "highest_score_improved": max_b > max_a,
            "wins": sum(diff > 0 for diff in raw_diffs), "ties": raw_diffs.count(0),
            "losses": sum(diff < 0 for diff in raw_diffs),
        }
    estimate = statistics.mean(actual) if actual else None
    ci95 = [percentile(combined_draws, p) / len(actual) for p in (0.025, 0.975)] if actual else None
    improvement = 100 * math.expm1(estimate) if estimate is not None else None
    ci_percent = [100 * math.expm1(limit) for limit in ci95] if ci95 is not None else None
    return {"pairs": win + tie + loss, "covered_n": sorted(grouped), "missing_pairs": missing,
            "wins": win, "ties": tie, "losses": loss, "log_difference": estimate,
            "improvement_percent": improvement, "ci95_percent": ci_percent, "per_n": per_n,
            "highest_score_improvements": sum(info["highest_score_improved"] for info in per_n.values())}


def analyze(summary, manifest, baseline, draws=10000, seed=1):
    variants = partition(summary["trials"])
    if baseline not in variants:
        raise ValueError(f"unknown baseline: {baseline}")
    budget = manifest["plan"]["budget"]
    axis = "time_ms" if budget["time_limit_ms"] is not None else "generated_nodes"
    end = budget["time_limit_ms"] if axis == "time_ms" else budget["max_generated_nodes"]
    if axis == "time_ms":
        grid = [end * i / 50 for i in range(51)]
    else:
        grid = sorted({end * i // 50 for i in range(51)})
    analyses = {}
    for variant, rows in variants.items():
        by_n = defaultdict(list)
        for row in rows:
            if row["status"] == "ok":
                by_n[row["n"]].append(row["metrics"]["history"])
        curves = {}
        for n, histories in sorted(by_n.items()):
            samples = [[] for _ in grid]
            for history in histories:
                points = [entry[axis] for entry in history]
                for point, scores in zip(grid, samples):
                    scores.append(history[bisect_right(points, point) - 1]["score"])
            curves[str(n)] = {
                "mean_auc": statistics.mean(auc(history, axis, end) for history in histories),
                "median": [statistics.median(scores) for scores in samples],
                "p25": [percentile(scores, 0.25) for scores in samples],
                "p75": [percentile(scores, 0.75) for scores in samples],
                "at_known_maximum": sum(n < len(MAXIMA) and h[-1]["score"] == MAXIMA[n] for h in histories),
            }
        analyses[variant] = curves
    comparisons = {name: paired_comparison(variants[baseline], rows, draws, seed)
                   for name, rows in variants.items() if name != baseline}
    additional = manifest["plan"].get("additional_comparisons", [])
    for base, candidate in additional:
        comparisons[f"{candidate} vs {base}"] = paired_comparison(variants[base], variants[candidate], draws, seed)
    strata = {}
    if manifest["plan"].get("stratify_by_proof_kind"):
        pairs = [(baseline, name, name) for name in variants if name != baseline]
        pairs += [(base, candidate, f"{candidate} vs {base}") for base, candidate in additional]
        for kind in ("wildcard", "concrete"):
            stratum = {name: [row for row in rows if (row["n"] <= 63) == (kind == "wildcard")]
                       for name, rows in variants.items()}
            if any(stratum.values()):
                strata[kind] = {name: paired_comparison(stratum[base], stratum[candidate], draws, seed)
                               for base, candidate, name in pairs}
    return {"schema_version": 1, "baseline": baseline, "bootstrap_draws": draws, "bootstrap_seed": seed,
            "practical_percent": PRACTICAL_PERCENT, "axis": axis, "axis_values": grid, "curves": analyses,
            "comparisons": comparisons, "comparisons_by_proof_kind": strata}


def report_style():
    return Path(__file__).with_name("report.css").read_text(encoding="utf-8")


def label(value, digits=3):
    return "—" if value is None else f"{value:,.{digits}f}"


def table(headings, rows):
    header = "".join(f'<th scope="col">{escape(str(value))}</th>' for value in headings)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>" for row in rows)
    return f'<div class="table"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'


def forest(comparisons):
    values = [(name, data["ci95_percent"], data["improvement_percent"]) for name, data in comparisons.items()
              if data["ci95_percent"] is not None]
    if not values:
        return ""
    low = min(0.0, min(interval[0] for _, interval, _ in values))
    high = max(PRACTICAL_PERCENT, max(interval[1] for _, interval, _ in values))
    ticks = [(low, label(low, 1)), (high, label(high, 1))]
    height = 80 + 38 * len(values)

    def x(value):
        return 74 + (value - low) / (high - low) * 738

    out = [f'<div class="chart-viewport"><svg class="chart" viewBox="0 0 1080 {height}" role="img" aria-label="改善率と95%信頼区間">',
           f'<line x1="{x(0):.2f}" x2="{x(0):.2f}" y1="10" y2="{height - 36}" class="grid"/>',
           f'<line x1="{x(PRACTICAL_PERCENT):.2f}" x2="{x(PRACTICAL_PERCENT):.2f}" '
           f'y1="10" y2="{height - 36}" class="threshold"/>']
    for i, (name, (left, right), point) in enumerate(values):
        y = 30 + 38 * i
        out.extend((f'<line x1="{x(left):.2f}" x2="{x(right):.2f}" y1="{y}" y2="{y}" class="interval"/>',
                    f'<circle cx="{x(point):.2f}" cy="{y}" r="5"/>',
                    f'<text x="836" y="{y + 4}">{escape(name)}</text>'))
    for value, tick in ticks:
        out.append(f'<text x="{x(value):.2f}" y="{height - 17}" text-anchor="middle">{tick}%</text>')
    out.append("</svg></div>")
    return "".join(out)


def curve_chart(sizes, analysis):
    palette = (
        ("#0759b8", ""), ("#a23d0c", "12 6"), ("#17764f", ""), ("#6e39a5", "4 6"),
        ("#aa245e", "16 6 4 6"), ("#785108", "3 5"), ("#00747d", "10 5"),
        ("#3b4355", "20 6"), ("#9a332c", ""), ("#4941ad", "7 5 2 5"),
        ("#456530", "8 6"), ("#854d68", "2 6"),
    )
    grid = analysis["axis_values"]
    time_axis = analysis["axis"] == "time_ms"
    axis = "経過時間 (ms)" if time_axis else "生成候補数"
    available = [n for n in sizes if any(n in values for values in analysis["curves"].values())]
    if not available:
        return "<p>有効な試行がありません。</p>"
    series = [(index, name, values, *palette[index % len(palette)])
              for index, (name, values) in enumerate(analysis["curves"].items()) if values]
    show_bands = len(series) <= 4
    panel_class = "curve-panel" if show_bands else "curve-panel hide-bands"
    options = "".join(f'<option value="curve-{n}">{n}</option>' for n in available)
    checked = " checked" if show_bands else ""
    out = [f'<div id="curve-panel" class="{panel_class}"><div class="chart-controls">'
           f'<label for="choose-n">カード枚数 N</label><select id="choose-n">{options}</select>'
           f'<label><input type="checkbox" id="show-bands"{checked}> 四分位帯を表示</label></div>',
           '<div class="legend" aria-label="表示する設定">']
    for index, name, _, color, dash in series:
        out.append(f'<label class="series-toggle"><input type="checkbox" data-toggle-series="{index}" checked>'
                   f'<svg viewBox="0 0 34 12" aria-hidden="true"><path d="M 0 6 H 34" stroke="{color}" '
                   f'stroke-width="3.5" stroke-dasharray="{dash}"/></svg>{escape(name)}</label>')
    out.append("</div>")
    for idx, n in enumerate(available):
        curves = [(index, name, values[n], color, dash) for index, name, values, color, dash in series if n in values]
        ceiling = max(1, max(max(curve["p75"]) for _, _, curve, _, _ in curves))

        def step_points(scores):
            points = [(94, 392 - scores[0] / ceiling * 336)]
            for point, score in zip(grid[1:], scores[1:]):
                x = 94 + point / (grid[-1] or 1) * 974
                points.extend(((x, points[-1][1]), (x, 392 - score / ceiling * 336)))
            return points

        def coordinates(points):
            return " ".join(f"{x:.2f},{y:.2f}" for x, y in points)

        hidden = " hidden" if idx else ""
        out.append(f'<div class="curve" id="curve-{n}"{hidden}><div class="chart-viewport">'
                   f'<svg class="chart score-plot" viewBox="0 0 1120 470" role="img" aria-label="N={n} の最良スコア推移">')
        for tick in (0, 0.25, 0.5, 0.75, 1):
            x, y = 94 + tick * 974, 392 - tick * 336
            time_digits = int(time_axis and grid[-1] < 20)
            out.append(f'<line x1="94" x2="1068" y1="{y}" y2="{y}" class="grid"/>'
                       f'<line x1="{x}" x2="{x}" y1="56" y2="392" class="grid"/>'
                       f'<text x="83" y="{y + 6}" text-anchor="end">{label(tick * ceiling, int(ceiling < 20))}</text>'
                       f'<text x="{x}" y="418" text-anchor="middle">{label(tick * grid[-1], time_digits)}</text>')
        out.append('<path d="M 94 56 V 392 H 1068" fill="none" class="axis"/>'
                   f'<text x="94" y="32" class="axis-label">最良スコア</text>'
                   f'<text x="581" y="454" text-anchor="middle" class="axis-label">{axis}</text>')
        for index, _, curve, color, _ in curves:
            polygon = step_points(curve["p75"]) + step_points(curve["p25"])[::-1]
            out.append(f'<polygon class="iqr" data-series="{index}" points="{coordinates(polygon)}" fill="{color}" opacity=".14"/>')
        for index, name, curve, color, dash in curves:
            out.append(f'<polyline class="curve-line" data-series="{index}" points="{coordinates(step_points(curve["median"]))}" '
                       f'stroke="{color}" stroke-dasharray="{dash}"><title>{escape(name)}</title></polyline>')
        out.append("</svg></div></div>")
    out.append("""</div><script>
const panel = document.getElementById("curve-panel");
panel.querySelector("#choose-n").addEventListener("change", ({ target }) => {
    for (const plot of panel.querySelectorAll(".curve")) plot.hidden = plot.id !== target.value;
});
panel.querySelector("#show-bands").addEventListener("change", ({ target }) => {
    panel.classList.toggle("hide-bands", !target.checked);
});
for (const toggle of panel.querySelectorAll("[data-toggle-series]")) {
    toggle.addEventListener("change", () => {
        for (const mark of panel.querySelectorAll('[data-series="' + toggle.dataset.toggleSeries + '"]')) {
            mark.style.display = toggle.checked ? "" : "none";
        }
    });
}
</script>""")
    return "".join(out)


def html_report(summary, manifest, cases, analysis):
    totals, breakdown, efficiency, by_n_diffs, excluded = [], [], [], [], []
    records, learning_rows, timing_rows = [], [], []
    sizes = sorted({str(case["n"]) for case in cases}, key=int)
    counters = ("generated_nodes", "expanded_nodes", "forced_flips", "size_prunes", "label_prunes", "depth_prunes",
                "beam_prunes", "duplicate_nodes", "depth_cache_hits", "depth_cache_misses", "depth_cache_states")
    for name, variant in summary["variants"].items():
        comparison = analysis["comparisons"].get(name, {})
        ci = comparison.get("ci95_percent")
        conclusion = "—"
        if ci is not None:
            if ci[0] <= 0 <= ci[1]:
                conclusion = "改善が明確でない"
            elif ci[0] >= PRACTICAL_PERCENT:
                conclusion = "実用差の基準に到達"
            elif ci[1] < 0:
                conclusion = "スコア低下"
            else:
                conclusion = "改善あり・実用差は未確認"
        counts = variant["status_counts"]
        rate = variant["success_rate"]
        totals.append((name, label(variant["mean_log1p_by_n_equal_weight"]), variant["performance_n_count"],
                       label(comparison.get("improvement_percent")),
                       " — " if ci is None else " ～ ".join(map(label, ci)),
                       f"{comparison['wins']}/{comparison['ties']}/{comparison['losses']}" if comparison else "—",
                       comparison.get("highest_score_improvements", "—"), len(comparison.get("missing_pairs", [])),
                       label(100 * rate, 1) if rate is not None else "—",
                       counts.get("ok", 0), variant["total"], counts.get("unsupported", 0), conclusion))
        for n, row in variant["by_n"].items():
            score = row["score"] or {}
            curve = analysis["curves"][name].get(n, {})
            breakdown.append((name, n, row["status_counts"].get("ok", 0),
                              *(label(score.get(metric)) for metric in ("mean", "median", "stdev", "min", "max", "p25", "p75")),
                              label(curve.get("mean_auc")), curve.get("at_known_maximum", "—") if int(n) < len(MAXIMA) else "—",
                              label((row["search_elapsed_ms"] or {}).get("mean")),
                              label(row.get("max_time_overrun_ms")),
                              label((row.get("cleanup_elapsed_ms") or {}).get("mean")),
                              label((row["generated_per_second"] or {}).get("mean"), 0),
                              label((row["expanded_per_second"] or {}).get("mean"), 0)))
            efficiency.append((name, n, *(label(row["counters_mean"].get(key), 1) for key in counters),
                               label((row["peak_rss_kib"] or {}).get("mean"), 0)))
            if record := row.get("record"):
                ok = row["status_counts"].get("ok", 0)
                records.append((name, n, record["start_score"], record["reference_score"],
                                f"{record['reached']}/{ok}", f"{record['improved']}/{ok}",
                                label(record["best_gain"], 0),
                                label((record["gain_from_start"] or {}).get("mean")),
                                label((record.get("relative_gain_from_start_percent") or {}).get("mean"), 5),
                                label((record["time_to_update_ms"] or {}).get("median"), 1)))
            if info := row.get("learning_mean"):
                fields = ("learning_anchor_visits", "learning_unique_anchor_visits", "anchor_revisit_rate",
                          "learning_certified_prefix", "learning_certified_anchor_count", "proof_visited",
                          "learning_expansions", "learning_horizon")
                learning_rows.append((name, n, *(label((info.get(k) or {}).get("mean")) for k in fields)))
            if timing := row.get("timing"):
                timing_rows.append((name, n, *(label((timing.get(key) or {}).get("mean")) for key in (
                    "search_other_elapsed_ms", "proof_elapsed_ms", "internal_verification_elapsed_ms",
                    "verification_elapsed_ms"))))
    for name, comparison in analysis["comparisons"].items():
        for n, diff in comparison.get("per_n", {}).items():
            by_n_diffs.append((name, n, diff["pairs"], label(diff["mean_raw_difference"]),
                               " ～ ".join(map(label, diff["raw_ci95"])), diff["baseline_max"], diff["candidate_max"]))
        for item in comparison.get("missing_pairs", []):
            excluded.append((name, item["n"], item["repeat_id"], item["seed"], item["baseline"], item["candidate"]))
    failed = [(row["variant"], row["case_id"], row["seed"], row["status"], row["failure_reason"], row["error"])
              for row in summary["trials"] if row["status"] != "ok"]
    inputs = escape(json.dumps({"manifest": manifest, "cases": cases}, ensure_ascii=False, indent=2))
    budget = manifest["plan"]["budget"]
    time_budget, node_budget = budget["time_limit_ms"], budget["max_generated_nodes"]
    budget_labels = []
    if time_budget is not None:
        budget_labels.append(f"{time_budget:,} ms / ケース")
    if node_budget is not None:
        budget_labels.append(f"最大 {node_budget:,} 候補 / ケース")
    budget_title = " ＋ ".join(budget_labels)
    record_section = ("<h2>基準記録への到達・更新</h2>" + table(
        ("設定", "N", "開始手数", "基準記録", "到達 / 成功", "更新 / 成功", "最高値の対記録差",
         "開始比の平均増分", "開始比の平均改善率 (%)", "更新までの中央値 ms（更新試行）"), records)
        if records else "")
    stratified = [(kind, name, result["pairs"], f"{result['wins']}/{result['ties']}/{result['losses']}",
                   label(result["improvement_percent"]), " ～ ".join(map(label, result["ci95_percent"] or [])))
                  for kind, series in analysis.get("comparisons_by_proof_kind", {}).items()
                  for name, result in series.items()]
    strata_section = ("<h2>盤面方式別の対応比較</h2>" +
                      table(("盤面方式", "設定", "ペア", "勝/分/敗", "改善率 (%)", "95% CI (%)"), stratified)
                      if stratified else "")
    learning_section = ("<h2>Learning Searchの探索状況</h2>" +
                        table(("設定", "N", "起点訪問", "異なる起点の訪問", "再探索率", "最終参照の証明済み切断位置",
                               "最終参照の証明済み起点", "証明ノード", "pivot拡張回数", "最終pivot"), learning_rows)
                        if learning_rows else "")
    timing_section = ("<h2>時間の内訳（平均 ms）</h2>" +
                      table(("設定", "N", "探索時間の残り", "証明探索", "記録採用時の内部検算", "外部の独立再生"),
                            timing_rows) if timing_rows else "")
    focus_rows = []
    for base, candidate in manifest["plan"].get("focus_comparisons", []):
        key = candidate if base == analysis["baseline"] else f"{candidate} vs {base}"
        for n, diff in analysis["comparisons"][key]["per_n"].items():
            focus_rows.append((f"{candidate} − {base}", n, diff["pairs"],
                               f"{diff['wins']}/{diff['ties']}/{diff['losses']}", label(diff["mean_raw_difference"]),
                               " ～ ".join(map(label, diff["raw_ci95"])), diff["baseline_max"], diff["candidate_max"]))
    focus_section = ("<h2>重点比較</h2>" +
                     table(("候補 − 基準", "N", "ペア数", "候補の勝/分/敗", "平均差（手）", "95% CI（手）",
                            "基準の最高", "候補の最高"), focus_rows) if focus_rows else "")
    return f"""<!doctype html>
<html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Topswops ベンチマーク</title>
<style>{report_style()}</style>
<main><header class="report-header"><h1>Topswops ベンチマーク</h1>
<p>{budget_title} ／ 基準 {escape(analysis["baseline"])} ／ {escape(manifest["plan"]["preset"])}</p></header>
{focus_section}
<h2>最良スコアの推移</h2>
<p>線は中央値、帯は第1〜第3四分位です。比較する設定を凡例から選べます。</p>
{curve_chart(sizes, analysis)}
<h2>総合比較</h2>
<p>主指標は N 内の log1p 平均を N 等重みで平均した値です。改善率は対応ペアの 1+スコアの幾何平均比に基づきます。
N≤4 は総合比較から除外します。成功率の分母からは未対応試行を除きます。</p>
{table(("設定", "平均 log1p", "N の数", "改善率 (%)", "95% CI (%)", "勝/引分/負", "最高値を更新したN",
        "欠損ペア", "成功率 (%)", "成功件数", "全件数", "未対応", "判定"), totals)}
<p>層別対応ありブートストラップ {analysis["bootstrap_draws"]:,} 回。破線は実用差の基準 +{PRACTICAL_PERCENT:g}%。
対応ペア数が少ない N では区間が狭くなり得ます。結果は測定した N に限ります。</p>
{forest(analysis["comparisons"])}
{strata_section}
{record_section}
{learning_section}
{timing_section}
<h2>N 別のスコアと処理速度</h2>
{table(("設定", "N", "成功件数", "平均", "中央値", "標準偏差", "最小", "最大", "p25", "p75",
        "平均 AUC", "既知最適値に到達", "平均探索 ms", "最大超過 ms", "平均解放 ms", "生成/秒", "展開/秒"), breakdown)}
<details><summary>N 別の対応ペアのスコア差</summary>
{table(("設定", "N", "ペア数", "平均差", "95% CI", "基準の最大値", "候補の最大値"), by_n_diffs)}</details>
<h2>探索効率</h2><p>各カウンタは正常試行の平均値です。</p>
{table(("設定", "N", *counters, "ピーク RSS (KiB)"), efficiency)}
<h2>失敗・未対応と欠損ペア</h2>
{table(("設定", "ケース", "seed", "状態", "理由", "詳細"), failed)}
{table(("設定", "N", "repeat", "seed", "基準の状態", "候補の状態"), excluded)}
<h2>実験条件</h2>
<p>探索時間に初期化と内部検証を含みます。プロセス時間と外部検証時間は CSV / JSON を参照してください。</p>
<details><summary>マニフェストとケース一覧</summary><pre>{inputs}</pre></details>
</main></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--baseline", default="baseline")
    args = parser.parse_args()
    try:
        summary, manifest, cases = (read_json(args.run / name) for name in ("summary.json", "manifest.json", "cases.json"))
        analysis = analyze(summary, manifest, args.baseline)
        write_json(args.run / "analysis.json", analysis)
        atomic_text(args.run / "report.html", lambda output: output.write(html_report(summary, manifest, cases, analysis)))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"error: {error}\n")
    print(args.run / "report.html")


if __name__ == "__main__":
    main()
