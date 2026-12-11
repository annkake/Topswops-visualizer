"""Basic per-variant and per-N statistics, with raw trial exports."""

from collections import Counter, defaultdict
import csv
import math
import statistics

if __package__:
    from .common import atomic_text, write_json
else:
    from common import atomic_text, write_json


def percentile(values, probability):
    ordered = sorted(values)
    index = probability * (len(ordered) - 1)
    low, weight = divmod(index, 1)
    low = int(low)
    return ordered[low] if not weight else ordered[low] + weight * (ordered[low + 1] - ordered[low])


def describe(values):
    if not values:
        return None
    return {"mean": statistics.mean(values), "median": statistics.median(values),
            "stdev": statistics.stdev(values) if len(values) > 1 else None,
            "min": min(values), "max": max(values),
            "p25": percentile(values, 0.25), "p75": percentile(values, 0.75)}


def partition(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["variant"]].append(row)
    return groups


def success_counts(rows):
    status = Counter(row["status"] for row in rows)
    supported = len(rows) - status["unsupported"]
    return {
        "total": len(rows), "status_counts": dict(status),
        "success_rate": status["ok"] / supported if supported else None,
        "failure_counts": dict(Counter(row["failure_reason"] for row in rows if row["status"] != "ok")),
    }


def rates(metrics, counter):
    return [m["stats"][counter] * 1000 / m["search_elapsed_ms"] for m in metrics if m["search_elapsed_ms"] > 0]


def summarize(rows):
    variants = {}
    for variant, trials in partition(rows).items():
        sizes = defaultdict(list)
        for trial in trials:
            sizes[trial["n"]].append(trial)
        by_n = {}
        n_log_means = []
        for n, group in sorted(sizes.items()):
            metrics = [trial["metrics"] for trial in group if trial["status"] == "ok"]
            scores = [m["best_score"] for m in metrics]
            if scores and n > 4:
                n_log_means.append(statistics.mean(map(math.log1p, scores)))
            by_n[str(n)] = {
                **success_counts(group), "score": describe(scores),
                "search_elapsed_ms": describe([m["search_elapsed_ms"] for m in metrics]),
                "cleanup_elapsed_ms": describe([m.get("cleanup_elapsed_ms", 0) for m in metrics]),
                "max_time_overrun_ms": max((max(0, m["search_elapsed_ms"] - m["time_limit_ms"])
                                            for m in metrics if m.get("time_limit_ms") is not None), default=None),
                "generated_per_second": describe(rates(metrics, "generated_nodes")),
                "expanded_per_second": describe(rates(metrics, "expanded_nodes")),
                "peak_rss_kib": describe([m["peak_rss_kib"] for m in metrics if m.get("peak_rss_kib") is not None]),
                "counters_mean": {key: statistics.mean(m["stats"][key] for m in metrics)
                                  for key in (metrics[0]["stats"] if metrics else {})},
            }
        variants[variant] = {
            **success_counts(trials),
            "mean_log1p_by_n_equal_weight": statistics.mean(n_log_means) if n_log_means else None,
            "performance_n_count": len(n_log_means), "by_n": by_n,
        }
    return variants


def write_summary(root, rows):
    write_json(root / "summary.json", {"schema_version": 1, "variants": summarize(rows), "trials": rows})

    def write(output):
        records = []
        for row in rows:
            record = {key: value for key, value in row.items() if key not in {"metrics", "sha256"}}
            metrics = row.get("metrics", {})
            for key, value in metrics.items():
                if key not in {"history", "config", "status", "stats"}:
                    record[key] = value
            record.update(metrics.get("stats", {}))
            records.append(record)
        fields = list(dict.fromkeys(key for record in records for key in record))
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

    atomic_text(root / "summary.csv", write)
