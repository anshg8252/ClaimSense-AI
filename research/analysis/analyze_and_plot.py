"""Phase 6: Reproducible statistical analysis, table export, and publication-quality plotting."""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "claimsense_mpl"))

import matplotlib  # type: ignore

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # type: ignore

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "research" / "results"
INVENTORY_PATH = REPO_ROOT / "research" / "inventory" / "research_inventory.json"
PLOTS_DIR = REPO_ROOT / "research" / "plots"
TABLES_DIR = REPO_ROOT / "research" / "tables"
PAPER_FIG_DIR = REPO_ROOT / "research" / "paper" / "figures"
PAPER_TBL_DIR = REPO_ROOT / "research" / "paper" / "tables"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.labelsize": 10,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "legend.fontsize": 8.5,
    "figure.dpi": 150,
    "savefig.dpi": 300,
    "axes.grid": True,
    "grid.alpha": 0.25,
    "axes.spines.top": False,
    "axes.spines.right": False,
})


def parse_mib(mem_str: str) -> float:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?i?B)", mem_str or "", re.IGNORECASE)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("g"):
        return val * 1024.0
    if unit.startswith("k"):
        return val / 1024.0
    return val


def parse_pct(pct_str: str) -> float:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*%", pct_str or "")
    return float(m.group(1)) if m else 0.0


def save_figure(fig: plt.Figure, stem: str) -> None:
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    PAPER_FIG_DIR.mkdir(parents=True, exist_ok=True)
    for out_dir in (PLOTS_DIR, PAPER_FIG_DIR):
        fig.savefig(out_dir / f"{stem}.png", dpi=300, bbox_inches="tight")
        fig.savefig(out_dir / f"{stem}.pdf", bbox_inches="tight")
    plt.close(fig)


def write_table(stem: str, headers: List[str], rows: List[List[Any]], caption: str, source_note: str) -> None:
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    PAPER_TBL_DIR.mkdir(parents=True, exist_ok=True)

    for out_dir in (TABLES_DIR, PAPER_TBL_DIR):
        csv_path = out_dir / f"{stem}.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows(rows)

        md_lines = [
            f"### {caption}",
            "",
            f"*Source: {source_note}*",
            "",
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(["---"] * len(headers)) + " |",
        ]
        for row in rows:
            md_lines.append("| " + " | ".join(str(x) for x in row) + " |")
        (out_dir / f"{stem}.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")


def main() -> None:
    exp04 = json.loads((REPO_ROOT / "reports" / "cardd4000" / "exp04_evaluation_results.json").read_text(encoding="utf-8"))
    phase5_hist = json.loads((REPO_ROOT / "reports" / "phase5" / "evaluation_results.json").read_text(encoding="utf-8"))
    exp05a = json.loads((RESULTS_DIR / "exp_05a_model_eval.json").read_text(encoding="utf-8"))
    exp05b = json.loads((RESULTS_DIR / "exp_05b_api_perf.json").read_text(encoding="utf-8"))
    exp05c = json.loads((RESULTS_DIR / "exp_05c_worker_recovery.json").read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # Table 1 & Fig 1: Historical Baseline Comparison (Immutable EXP-04)
    # ------------------------------------------------------------------
    p5_m = phase5_hist["overall_metrics"]
    exp04_v8n = exp04["baseline_cardd4000_test"]["overall_metrics"]
    exp04_m = exp04["overall_metrics"]
    v8n_p = float(exp04_v8n["precision"])
    v8n_r = float(exp04_v8n["recall"])
    v8n_f1 = round((2 * v8n_p * v8n_r) / (v8n_p + v8n_r), 5)

    t1_headers = [
        "Experiment / Model",
        "Dataset Split (Test N)",
        "Precision",
        "Recall",
        "F1-Score",
        "mAP@50",
        "mAP@50-95",
        "Reported Batch-1 Latency (ms)",
    ]
    t1_rows = [
        [
            "Phase 5 Legacy (YOLOv8n)",
            f"CarDD-300 ({phase5_hist['num_test_images']})",
            f"{p5_m['precision']:.4f}",
            f"{p5_m['recall']:.4f}",
            f"{p5_m['f1_score']:.4f}",
            f"{p5_m['map50']:.4f}",
            f"{p5_m['map50_95']:.4f}",
            f"{phase5_hist['latency_ms']['total_per_image_ms']:.2f} (CPU)",
        ],
        [
            "CarDD-4000 Baseline (YOLOv8n)",
            f"CarDD-4000 ({exp04['num_test_images']})",
            f"{v8n_p:.4f}",
            f"{v8n_r:.4f}",
            f"{v8n_f1:.4f} (derived)",
            f"{exp04_v8n['map50']:.4f}",
            f"{exp04_v8n['map50_95']:.4f}",
            "Not recorded in JSON",
        ],
        [
            "EXP-04 Production (YOLOv8s)",
            f"CarDD-4000 ({exp04['num_test_images']})",
            f"{exp04_m['precision']:.4f}",
            f"{exp04_m['recall']:.4f}",
            f"{exp04_m['f1_score']:.4f}",
            f"{exp04_m['map50']:.4f}",
            f"{exp04_m['map50_95']:.4f}",
            f"{exp04['batch1_latency_metrics']['wall_latency_mean_ms']:.2f} (RTX 3050 FP16)",
        ],
    ]
    write_table(
        "table1_model_historical_accuracy",
        t1_headers,
        t1_rows,
        "Table 1: Immutable Historical Model Evaluation Metrics",
        "reports/cardd4000/exp04_evaluation_results.json & reports/phase5/evaluation_results.json (Live test re-eval BLOCKED locally)",
    )

    models_labels = ["Phase 5 YOLOv8n\n(CarDD-300)", "YOLOv8n\n(CarDD-4000)", "EXP-04 YOLOv8s\n(CarDD-4000)"]
    metrics_keys = ["Precision", "Recall", "mAP@50", "mAP@50-95"]
    vals_matrix = [
        [p5_m["precision"], p5_m["recall"], p5_m["map50"], p5_m["map50_95"]],
        [v8n_p, v8n_r, exp04_v8n["map50"], exp04_v8n["map50_95"]],
        [exp04_m["precision"], exp04_m["recall"], exp04_m["map50"], exp04_m["map50_95"]],
    ]
    x = list(range(len(models_labels)))
    w = 0.19
    colors = ["#2563eb", "#0d9488", "#d97706", "#7c3aed"]
    fig, ax = plt.subplots(figsize=(8.6, 4.6))
    for m_idx, m_name in enumerate(metrics_keys):
        offsets = [xi + (m_idx - 1.5) * w for xi in x]
        ys = [vals_matrix[row_i][m_idx] for row_i in range(len(models_labels))]
        bars = ax.bar(offsets, ys, width=w, label=m_name, color=colors[m_idx], edgecolor="#1f2937", linewidth=0.5)
        for b, val in zip(bars, ys):
            ax.text(b.get_x() + b.get_width() / 2.0, val + 0.015, f"{val:.3f}", ha="center", va="bottom", fontsize=7.5)
    ax.set_xticks(x)
    ax.set_xticklabels(models_labels)
    ax.set_ylim(0.0, 0.96)
    ax.set_ylabel("Score (0.0 – 1.0)")
    ax.set_title("Historical Detection Benchmark Comparison (Immutable Baseline Reports)\nNote: Fresh ground-truth re-evaluation is BLOCKED locally (no raw test images)")
    ax.legend(loc="upper left", ncol=4, frameon=True)
    save_figure(fig, "fig1_historical_model_comparison")

    # ------------------------------------------------------------------
    # Table 2 & Fig 2: EXP-04 Per-Class Performance
    # ------------------------------------------------------------------
    per_cls = exp04["per_class_metrics"]
    cls_names = list(per_cls.keys())
    t2_headers = ["Damage Class", "GT Instances", "Precision", "Recall", "mAP@50", "mAP@50-95"]
    t2_rows = [
        [
            cname,
            per_cls[cname]["gt_instances"],
            f"{per_cls[cname]['precision']:.4f}",
            f"{per_cls[cname]['recall']:.4f}",
            f"{per_cls[cname]['map50']:.4f}",
            f"{per_cls[cname]['map50_95']:.4f}",
        ]
        for cname in cls_names
    ]
    write_table(
        "table2_exp04_per_class_metrics",
        t2_headers,
        t2_rows,
        "Table 2: EXP-04 YOLOv8s Per-Class Evaluation on CarDD-4000 Test Split (374 Images)",
        "reports/cardd4000/exp04_evaluation_results.json (Raw confusion matrix TP/FP/FN counts not stored in artifact)",
    )

    fig, ax = plt.subplots(figsize=(9.2, 4.8))
    y_pos = list(range(len(cls_names)))
    h = 0.2
    y_labels = [f"{c} (n={per_cls[c]['gt_instances']})" for c in cls_names]
    series_cfg = [
        ("Precision", "precision", "#2563eb", -1.5 * h),
        ("Recall", "recall", "#059669", -0.5 * h),
        ("mAP@50", "map50", "#d97706", 0.5 * h),
        ("mAP@50-95", "map50_95", "#dc2626", 1.5 * h),
    ]
    for label, key, col, shift in series_cfg:
        vals = [per_cls[c][key] for c in cls_names]
        bars = ax.barh([yi + shift for yi in y_pos], vals, height=h, label=label, color=col, edgecolor="#1f2937", linewidth=0.4)
        for b, v in zip(bars, vals):
            ax.text(v + 0.012, b.get_y() + b.get_height() / 2.0, f"{v:.3f}", va="center", ha="left", fontsize=7.5)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(y_labels)
    ax.invert_yaxis()
    ax.set_xlim(0.0, 1.09)
    ax.set_xlabel("Metric Score (0.0 – 1.0)")
    ax.set_title("EXP-04 YOLOv8s Per-Class Metrics (CarDD-4000 Test, conf=0.15, iou=0.45)\nRaw per-image TP/FP/FN confusion matrix unavailable locally")
    ax.legend(loc="lower right", frameon=True)
    save_figure(fig, "fig2_exp04_per_class_metrics")

    # ------------------------------------------------------------------
    # Table 3 & Fig 3: EXP-05A CPU Inference Latency & Footprint
    # ------------------------------------------------------------------
    t3_headers = [
        "Checkpoint",
        "Params",
        "Size (MB)",
        "Run Mean ± Std (ms)",
        "95% Student-t CI (ms)",
        "Pooled p50 / p95 / p99 (ms)",
        "Throughput (FPS)",
        "RSS Delta (MB)",
    ]
    t3_rows = []
    short_names = {
        "models/cardd4000/yolov8s_best.pt": "EXP-04 YOLOv8s",
        "models/cardd4000/yolov8n_best.pt": "CarDD-4000 YOLOv8n",
        "models/phase5/best.pt": "Phase 5 YOLOv8n",
    }
    m_list = exp05a["models"]
    for m in m_list:
        rl = m["run_level_wall_ms"]
        al = m["all_samples_wall_ms"]
        t3_rows.append([
            short_names.get(m["checkpoint"], m["checkpoint"]),
            f"{m['parameter_count']:,}",
            f"{m['file_size_mb']:.2f}",
            f"{rl['mean']:.2f} ± {rl['std']:.2f}",
            f"[{rl['ci95_low']:.2f}, {rl['ci95_high']:.2f}]",
            f"{al['p50']:.2f} / {al['p95']:.2f} / {al['p99']:.2f}",
            f"{al['throughput_fps']:.2f}",
            f"{m['rss_delta_mb']:.2f}",
        ])
    write_table(
        "table3_exp05a_cpu_inference",
        t3_headers,
        t3_rows,
        "Table 3: EXP-05A Batch-1 CPU Inference Latency & Memory Footprint (n=3 runs x 10 iters, 640x640)",
        "research/results/exp_05a_model_eval.json (EXP-05A-MODEL-LATENCY-CPU, torch CPU-only 2.15.0+cpu)",
    )

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.3))
    m_labels = [short_names.get(m["checkpoint"], m["checkpoint"]) for m in m_list]
    means = [m["run_level_wall_ms"]["mean"] for m in m_list]
    ci_half = [m["run_level_wall_ms"]["ci95_half_width"] for m in m_list]
    p95s = [m["all_samples_wall_ms"]["p95"] for m in m_list]
    sizes = [m["file_size_mb"] for m in m_list]
    rss_d = [max(0.0, m["rss_delta_mb"]) for m in m_list]

    bars1 = ax1.bar(m_labels, means, yerr=ci_half, capsize=5, color=["#1d4ed8", "#0d9488", "#64748b"], edgecolor="#111827")
    ax1.scatter(range(len(m_labels)), p95s, color="#dc2626", zorder=5, label="Pooled p95 Latency (ms)")
    for b, val in zip(bars1, means):
        ax1.text(b.get_x() + b.get_width() / 2.0, val + 3.0, f"{val:.1f} ms", ha="center", va="bottom", fontsize=8.5)
    ax1.set_ylabel("Latency (ms)")
    ax1.set_title("EXP-05A: Batch-1 CPU Wall Latency\n(Bars = Mean ± 95% t-CI, n=3 runs)")
    ax1.set_ylim(0, max(p95s) * 1.28)
    ax1.legend(loc="upper right")

    x2 = list(range(len(m_labels)))
    w2 = 0.34
    b_sz = ax2.bar([i - w2 / 2 for i in x2], sizes, width=w2, label="Checkpoint Size (MB)", color="#4f46e5", edgecolor="#111827")
    b_rs = ax2.bar([i + w2 / 2 for i in x2], rss_d, width=w2, label="Load RSS Delta (MB)", color="#f59e0b", edgecolor="#111827")
    for b, val in zip(list(b_sz) + list(b_rs), sizes + rss_d):
        ax2.text(b.get_x() + b.get_width() / 2.0, val + 1.0, f"{val:.1f}", ha="center", va="bottom", fontsize=8)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(m_labels)
    ax2.set_ylabel("Megabytes (MB)")
    ax2.set_title("EXP-05A: Model Weight Size & Load RAM Delta")
    ax2.set_ylim(0, max(sizes + rss_d) * 1.25)
    ax2.legend(loc="upper right")
    save_figure(fig, "fig3_model_latency_footprint")

    # ------------------------------------------------------------------
    # Table 4 & Fig 4: EXP-05B API Latency & Throughput
    # ------------------------------------------------------------------
    s_list = exp05b["summaries"]
    t4_headers = [
        "Endpoint",
        "Concurrency (c)",
        "Success / Total",
        "Mean ± Std (ms)",
        "95% t-CI Mean (ms)",
        "p50 / p95 / p99 (ms)",
        "Throughput Mean ± Std (req/s)",
    ]
    t4_rows = []
    for s in s_list:
        rm = s["run_level_mean_latency_ms"]
        pl = s["pooled_latency_ms"]
        tp = s["run_level_throughput_rps"]
        t4_rows.append([
            s["workload"],
            s["concurrency"],
            f"{s['successful_requests']} / {s['total_requests']} ({s['error_rate_percent']:.1f}% err)",
            f"{rm['mean']:.2f} ± {rm['std']:.2f}",
            f"[{rm['ci95_low']:.2f}, {rm['ci95_high']:.2f}]",
            f"{pl['p50']:.2f} / {pl['p95']:.2f} / {pl['p99']:.2f}",
            f"{tp['mean']:.2f} ± {tp['std']:.2f}",
        ])
    write_table(
        "table4_exp05b_api_performance",
        t4_headers,
        t4_rows,
        "Table 4: EXP-05B Live Docker HTTP API Latency & Throughput (Nginx -> Gunicorn gthread -> SQLite WAL)",
        "research/results/exp_05b_api_perf.json (EXP-05B-API-PERF, n=3 runs per concurrency level)",
    )

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.8, 4.4))
    w_labels = [f"{s['workload'].replace('/api', '')}\n[c={s['concurrency']}]" for s in s_list]
    p50s = [s["pooled_latency_ms"]["p50"] for s in s_list]
    p95s_b = [s["pooled_latency_ms"]["p95"] for s in s_list]
    p99s_b = [s["pooled_latency_ms"]["p99"] for s in s_list]
    xb = list(range(len(w_labels)))
    wb = 0.25
    ax1.bar([i - wb for i in xb], p50s, width=wb, label="p50 (ms)", color="#2563eb")
    ax1.bar(xb, p95s_b, width=wb, label="p95 (ms)", color="#f59e0b")
    ax1.bar([i + wb for i in xb], p99s_b, width=wb, label="p99 (ms)", color="#dc2626")
    ax1.set_xticks(xb)
    ax1.set_xticklabels(w_labels, rotation=25, ha="right", fontsize=8)
    ax1.set_ylabel("Response Latency (ms)")
    ax1.set_title("EXP-05B: API Latency Percentiles Across Concurrency")
    ax1.legend(loc="upper left")

    workloads_unique = ["GET /api/health/ready", "GET /api/claims/<id>", "POST /api/claims/<id>/verdict"]
    wl_colors = {"GET /api/health/ready": "#2563eb", "GET /api/claims/<id>": "#059669", "POST /api/claims/<id>/verdict": "#9333ea"}
    for wl in workloads_unique:
        sub = [s for s in s_list if s["workload"] == wl]
        cs = [s["concurrency"] for s in sub]
        rps = [s["run_level_throughput_rps"]["mean"] for s in sub]
        rps_sd = [s["run_level_throughput_rps"]["std"] for s in sub]
        ax2.errorbar(cs, rps, yerr=rps_sd, marker="o", capsize=4, linewidth=2, label=wl.replace("/api", ""), color=wl_colors[wl])
    ax2.set_xticks([1, 2, 4])
    ax2.set_xlabel("Concurrent Threads (c)")
    ax2.set_ylabel("Throughput (requests / second)")
    ax2.set_title("EXP-05B: API Throughput vs Concurrency\n(Single-Process Flask/Gunicorn + SQLite WAL)")
    ax2.legend(loc="best", fontsize=8)
    save_figure(fig, "fig4_api_latency_throughput")

    # ------------------------------------------------------------------
    # Table 5 & Fig 5: EXP-05C Worker Queue & Restart Recovery
    # ------------------------------------------------------------------
    pt = exp05c["pooled_task_timings_s"]
    rt = exp05c["run_level_timings_s"]
    rec = exp05c["restart_recovery_summary_s"]
    t5_headers = ["Metric / Operation", "Sample Count (n)", "Mean ± Std (s)", "95% Student-t CI (s)", "Min / Max (s)"]
    t5_rows = [
        [
            "Async Queue Wait (Submit -> Start)",
            f"{pt['queue_wait_s']['n']} tasks ({rt['queue_wait_s']['n']} runs)",
            f"{rt['queue_wait_s']['mean']:.3f} ± {rt['queue_wait_s']['std']:.3f}",
            f"[{rt['queue_wait_s']['ci95_low']:.3f}, {rt['queue_wait_s']['ci95_high']:.3f}]",
            f"{pt['queue_wait_s']['min']:.3f} / {pt['queue_wait_s']['max']:.3f}",
        ],
        [
            "Worker Execution Time (OCR + YOLO + Verify)",
            f"{pt['execution_s']['n']} tasks ({rt['execution_s']['n']} runs)",
            f"{rt['execution_s']['mean']:.3f} ± {rt['execution_s']['std']:.3f}",
            f"[{rt['execution_s']['ci95_low']:.3f}, {rt['execution_s']['ci95_high']:.3f}]",
            f"{pt['execution_s']['min']:.3f} / {pt['execution_s']['max']:.3f}",
        ],
        [
            "End-to-End Claim Pipeline Time",
            f"{pt['e2e_s']['n']} tasks ({rt['e2e_s']['n']} runs)",
            f"{rt['e2e_s']['mean']:.3f} ± {rt['e2e_s']['std']:.3f}",
            f"[{rt['e2e_s']['ci95_low']:.3f}, {rt['e2e_s']['ci95_high']:.3f}]",
            f"{pt['e2e_s']['min']:.3f} / {pt['e2e_s']['max']:.3f}",
        ],
        [
            "Worker Restart -> Healthy Recovery",
            f"{rec['worker_restart']['n']} trials",
            f"{rec['worker_restart']['mean']:.3f} ± {rec['worker_restart']['std']:.3f}",
            f"[{rec['worker_restart']['ci95_low']:.3f}, {rec['worker_restart']['ci95_high']:.3f}]",
            f"{rec['worker_restart']['min']:.3f} / {rec['worker_restart']['max']:.3f}",
        ],
        [
            "Redis Restart -> Healthy + API Ready",
            f"{rec['redis_restart']['n']} trials",
            f"{rec['redis_restart']['mean']:.3f} ± {rec['redis_restart']['std']:.3f}",
            f"[{rec['redis_restart']['ci95_low']:.3f}, {rec['redis_restart']['ci95_high']:.3f}]",
            f"{rec['redis_restart']['min']:.3f} / {rec['redis_restart']['max']:.3f}",
        ],
    ]
    write_table(
        "table5_exp05c_worker_and_recovery",
        t5_headers,
        t5_rows,
        "Table 5: EXP-05C Background Worker Queue Execution & Container Restart Recovery",
        "research/results/exp_05c_worker_recovery.json (EXP-05C-WORKER-RECOVERY)",
    )

    with (RESULTS_DIR / "exp_05c_worker_tasks_raw.csv").open("r", encoding="utf-8") as f:
        task_raw = list(csv.DictReader(f))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.3))
    run_ids = sorted({int(r["run"]) for r in task_raw})
    wait_by_run = [sum(float(r["queue_wait_s"]) for r in task_raw if int(r["run"]) == rn) / 3.0 for rn in run_ids]
    exec_by_run = [sum(float(r["execution_s"]) for r in task_raw if int(r["run"]) == rn) / 3.0 for rn in run_ids]
    sub_by_run = [sum(float(r["submit_http_s"]) for r in task_raw if int(r["run"]) == rn) / 3.0 for rn in run_ids]
    xr = [f"Run {rn}" for rn in run_ids]
    ax1.bar(xr, sub_by_run, label="HTTP 202 Intake (s)", color="#6366f1")
    ax1.bar(xr, wait_by_run, bottom=sub_by_run, label="Queue Wait (s)", color="#f59e0b")
    bot2 = [sub_by_run[i] + wait_by_run[i] for i in range(len(xr))]
    ax1.bar(xr, exec_by_run, bottom=bot2, label="Worker Execution (s)", color="#059669")
    for i in range(len(xr)):
        tot = bot2[i] + exec_by_run[i]
        ax1.text(i, tot + 0.08, f"{tot:.2f}s", ha="center", va="bottom", fontsize=8.5)
    ax1.set_ylabel("Duration (seconds)")
    ax1.set_title("EXP-05C: Async Pipeline Stage Breakdown\n(3 batches x 3 claims)")
    ax1.set_ylim(0, max(bot2[i] + exec_by_run[i] for i in range(len(xr))) * 1.25)
    ax1.legend(loc="upper right", fontsize=8)

    rec_labels = ["Worker Container\nRestart -> Healthy", "Redis Container\nRestart -> Ready"]
    rec_means = [rec["worker_restart"]["mean"], rec["redis_restart"]["mean"]]
    rec_cis = [rec["worker_restart"]["ci95_half_width"], rec["redis_restart"]["ci95_half_width"]]
    bars_r = ax2.bar(rec_labels, rec_means, yerr=rec_cis, capsize=5, color=["#0284c7", "#dc2626"], edgecolor="#111827")
    for b, val in zip(bars_r, rec_means):
        ax2.text(b.get_x() + b.get_width() / 2.0, val + 0.3, f"{val:.2f} s", ha="center", va="bottom", fontsize=9)
    ax2.set_ylabel("Recovery Duration (seconds)")
    ax2.set_title("EXP-05C: Service Restart Recovery Time\n(Mean ± 95% t-CI, n=3 trials)")
    ax2.set_ylim(0, max(rec_means[i] + (rec_cis[i] or 0) for i in range(2)) * 1.28)
    save_figure(fig, "fig5_worker_pipeline_and_recovery")

    # ------------------------------------------------------------------
    # Table 6 & Fig 6: Container Resource Utilization Profile
    # ------------------------------------------------------------------
    steady_c = exp05c["resource_telemetry_steady"]["containers"]
    post_c = exp05c["resource_telemetry_post_recovery"]["containers"]
    c_names = ["claimsense-app", "claimsense-worker", "claimsense-redis", "claimsense-nginx", "claimsense-backup"]
    t6_headers = ["Container", "Health", "Steady Mem (MiB)", "Post-Recovery Mem (MiB)", "Steady CPU (%)", "Restart Count"]
    t6_rows = []
    for cn in c_names:
        sc = steady_c.get(cn, {})
        pc = post_c.get(cn, {})
        t6_rows.append([
            cn,
            pc.get("health", sc.get("health", "unknown")),
            f"{parse_mib(sc.get('mem_used_parsed', '0')):.1f} ({sc.get('mem_percent_str', '0%')})",
            f"{parse_mib(pc.get('mem_used_parsed', '0')):.1f} ({pc.get('mem_percent_str', '0%')})",
            f"{parse_pct(sc.get('cpu_percent_str', '0%')):.2f}%",
            pc.get("restart_count", sc.get("restart_count", 0)),
        ])
    write_table(
        "table6_container_resources",
        t6_headers,
        t6_rows,
        "Table 6: Docker Compose Container Resource Footprint (Steady vs Post-Recovery)",
        "research/results/exp_05c_worker_recovery.json",
    )

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.3))
    short_c = [c.replace("claimsense-", "") for c in c_names]
    mem_steady = [parse_mib(steady_c.get(c, {}).get("mem_used_parsed", "0")) for c in c_names]
    mem_post = [parse_mib(post_c.get(c, {}).get("mem_used_parsed", "0")) for c in c_names]
    cpu_steady = [parse_pct(steady_c.get(c, {}).get("cpu_percent_str", "0%")) for c in c_names]
    cpu_post = [parse_pct(post_c.get(c, {}).get("cpu_percent_str", "0%")) for c in c_names]

    xc = list(range(len(short_c)))
    wc = 0.35
    ax1.bar([i - wc / 2 for i in xc], mem_steady, width=wc, label="During Active Steady State", color="#2563eb")
    ax1.bar([i + wc / 2 for i in xc], mem_post, width=wc, label="Post Restart Recovery", color="#059669")
    for i in xc:
        ax1.text(i - wc / 2, mem_steady[i] + 4, f"{mem_steady[i]:.0f}", ha="center", va="bottom", fontsize=7.5)
        ax1.text(i + wc / 2, mem_post[i] + 4, f"{mem_post[i]:.0f}", ha="center", va="bottom", fontsize=7.5)
    ax1.set_xticks(xc)
    ax1.set_xticklabels(short_c)
    ax1.set_ylabel("Memory Usage (MiB)")
    ax1.set_title("Container RAM Footprint")
    ax1.set_ylim(0, max(mem_steady + mem_post) * 1.22)
    ax1.legend(loc="upper right", fontsize=8)

    ax2.bar([i - wc / 2 for i in xc], cpu_steady, width=wc, label="During Active Steady State", color="#f59e0b")
    ax2.bar([i + wc / 2 for i in xc], cpu_post, width=wc, label="Post Restart Recovery", color="#dc2626")
    ax2.set_xticks(xc)
    ax2.set_xticklabels(short_c)
    ax2.set_ylabel("CPU Utilization (%)")
    ax2.set_title("Container CPU Snapshot (%)")
    ax2.legend(loc="upper right", fontsize=8)
    save_figure(fig, "fig6_container_resource_profile")

    print("Phase 6 analysis completed: 6 tables and 6 figures (PNG+PDF) generated.")


if __name__ == "__main__":
    main()
