# Final Test-Set Split & Confusion Matrix Audit (`CarDD_4000`)

**Audit Date:** 2026-12-11  
**Audit Mode:** Strictly READ-ONLY (zero modifications to checkpoints, datasets, existing reports, or production files)  
**Target Evaluation Audited:**  
- Script: [scripts/run_final_test_head_to_head.py](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/scripts/run_final_test_head_to_head.py)  
- Log: [reports/final_test_head_to_head/evaluation_log.txt](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/reports/final_test_head_to_head/evaluation_log.txt)  
- JSON: [reports/final_test_head_to_head/final_test_comparison.json](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/reports/final_test_head_to_head/final_test_comparison.json)  
- Report: [reports/final_test_head_to_head/FINAL_TEST_COMPARISON.md](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/reports/final_test_head_to_head/FINAL_TEST_COMPARISON.md)

---

## Executive Verdict

1. **Zero Split Contamination — 100% Verified on `CarDD_4000/test` (`374` images, `785` annotations):** Every reported metric—overall `Precision`, `Recall`, `mAP@50`, `mAP@50–95`, per-class `AP`/`P`/`R`, confusion matrices (`confusion_matrix.png` / `confusion_matrix_normalized.png`), `TP`/`FP`/`FN` counts, and `batch=1` latency benchmarks—was computed strictly from the untouched **`test` split** (`374` images, `785` GT boxes), **not** the validation split (`810` images, `1,744` GT boxes).
2. **No Split Error or Arithmetic Bug — Root Cause of Large `fp_from_background` Identified:** The large background false-positive totals (`18,573` for Model A; `7,571` for Model B) and raw CM `TP` ordering (`674` vs `653`) do **not** come from a validation split leak. Source inspection of Ultralytics `8.4.229` (`DetectionValidator.update_metrics`) proves that Ultralytics feeds `conf=self.args.conf` (`0.001`) into `ConfusionMatrix.process_batch()`, populating the matrix with every post-NMS box down to `0.1%` confidence rather than its default `conf=0.25`. No `audit_correction/` re-run was triggered so the untouched test set is not re-evaluated or threshold-tuned without explicit instruction.

---

## 1. Audit Checklist Summary (PASS / FAIL)

| # | Audit Verification | Status | Summary Finding |
|---|---|---|---|
| 1 | Trace exact `data.yaml` and `split` argument across all metrics | **PASS** | `CarDD_4000/data.yaml` (`test: test/images`) + `EVAL_SETTINGS["split"] = "test"` used for all metrics, CM, FP/FN, and per-class scores. |
| 2 | Confirm every reported metric came from `split="test"` | **PASS** | Proven by log cache path (`...\test\labels.cache`), `374 / 785` counts, CM column sums (`785`), and `val_batch0_labels.jpg` test image IDs. |
| 3 | Check evaluation script for accidental `split="val"` or val paths | **PASS** | Zero references to `split="val"` or `val/images` in [run_final_test_head_to_head.py](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/scripts/run_final_test_head_to_head.py). `val:` log prefixes are hardcoded Ultralytics logger labels. |
| 4 | Independently verify expected `test` split (`374` imgs, `785` anns, `6` classes) | **PASS** | Direct filesystem count confirmed `test`: `374` imgs, `374` labels, `785` anns across 6 classes (`val` has `810` imgs / `1,744` anns). |
| 5 | Verify CM & `TP`/`FP`/`FN` consistency with test evaluation | **PASS** *(with critical `conf=0.001` caveat)* | Mathematically exact and byte-identical to `model.val(split="test", conf=0.001, iou=0.7)` outputs; however, `conf=0.001` inflates background FPs and low-confidence CM matches compared to `conf=0.25` or PR Recall. |
| 6 | Verify latency benchmark image source | **PASS** | Uses strictly all `374` images from `CarDD_4000\test\images` (`line 304`), 10-image warmup + 374 timed sequential runs at `batch=1`, `conf=0.25`. |
| 7 | Verify SHA-256 hashes of both checkpoints (untouched) | **PASS** | Model A (`b70d917c...9bd9e`), Model B (`691be312...8003`), and Production Phase 5 (`90d489e4...5565`) match before & after via `Get-FileHash`. |

---

## 2. Detailed Trace of Dataset YAML, Script Code & Logs

### 2.1 Dataset Configuration ([data.yaml](file:///C:/Users/ansh9/Desktop/Claimsense%20Ai/datasets/CarDD_4000/data.yaml))

```yaml
# ClaimSense AI - CarDD 4000
path: "C:/Users/ansh9/Desktop/Claimsense Ai/datasets/CarDD_4000"
train: train/images
val: val/images
test: test/images

nc: 6
names:
  0: "dent"
  1: "scratch"
  2: "crack"
  3: "glass shatter"
  4: "lamp broken"
  5: "tire flat"
```

### 2.2 Evaluation Script Trace ([scripts/run_final_test_head_to_head.py](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/scripts/run_final_test_head_to_head.py))

- **Lines 38–40:** Hardcoded test paths:
  ```python
  DATA_YAML = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml")
  TEST_IMAGES_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\images")
  TEST_LABELS_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels")
  ```
- **Lines 51–61:** Single shared evaluation dictionary passed to both models:
  ```python
  EVAL_SETTINGS = {
      "split": "test",
      "imgsz": 640,
      "batch": 4,
      "workers": 2,
      "conf": 0.001,
      "iou": 0.7,
      "device": 0,
      "half": True,
      "plots": True,
  }
  ```
- **Lines 286 & 290:** Both models invoke `model.val()` once with `**EVAL_SETTINGS`:
  ```python
  eval_a_obj = model_a.val(data=str(DATA_YAML), project=str(OUT_DIR), name="model_a_eval", exist_ok=True, **EVAL_SETTINGS)
  res_a = extract_eval_results(eval_a_obj)
  ...
  eval_b_obj = model_b.val(data=str(DATA_YAML), project=str(OUT_DIR), name="model_b_eval", exist_ok=True, **EVAL_SETTINGS)
  res_b = extract_eval_results(eval_b_obj)
  ```
- **Lines 153–184 (`extract_eval_results`):** Extracts overall `Precision`/`Recall`/`mAP50`/`mAP50_95`, per-class `AP`/`P`/`R`, `cm_raw = metrics_obj.confusion_matrix.matrix.tolist()`, and `fp_fn = extract_cm_fp_fn(cm_raw, names)` from the exact same `eval_a_obj` / `eval_b_obj` returned by `split="test"`.
- **Lines 294–301:** Copies the 4 generated PNGs (`model_a_eval/confusion_matrix*.png` and `model_b_eval/confusion_matrix*.png`) into `reports/final_test_head_to_head/` via `shutil.copy2`.
- **Scan for accidental `"val"` references in script:** Searching `"val"` across `run_final_test_head_to_head.py` yielded only method calls (`model_a.val`, `model_b.val`), JSON key `"val_speed_ms_per_img"`, and substrings `"eval"` / `"values"`. There are **zero references** to `split="val"`, `val/images`, or `val/labels`.

### 2.3 Ultralytics `BaseValidator` Resolution & Log Proof ([evaluation_log.txt](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/reports/final_test_head_to_head/evaluation_log.txt))

Inside Ultralytics `BaseValidator.__call__`, dataset resolution uses `self.args.split`:
```python
self.data = check_det_dataset(self.args.data, split=self.args.split)
...
self.dataloader = self.dataloader or self.get_dataloader(self.data.get(self.args.split), self.args.batch)
```

Log excerpts from `evaluation_log.txt` prove both runs loaded `CarDD_4000\test`:
- **Model A (Lines 11 & 50–56):**
  ```text
  val: Scanning C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels.cache... 374 images, 0 backgrounds, 0 corrupt: 100% ━━━━━━━━━━━━ 374/374  0.0s
  ...
                     all        374        785      0.734      0.639      0.691      0.536
  ```
- **Model B (Lines 66 & 105–111):**
  ```text
  val: Scanning C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels.cache... 374 images, 0 backgrounds, 0 corrupt: 100% ━━━━━━━━━━━━ 374/374  0.0s
  ...
                     all        374        785      0.806      0.655      0.713      0.563
  ```

### 2.4 Visual Sample & File-Hash Proof on Rendered Plots

- Although Ultralytics always names batch preview images `val_batch0_labels.jpg`, visual inspection of `model_a_eval/val_batch0_labels.jpg` (`151,902` bytes, identical byte size to `model_b_eval/val_batch0_labels.jpg`) shows filenames **`002728.jpg`**, **`003872.jpg`**, **`002661.jpg`**, and **`002597.jpg`**.
- Direct filesystem verification confirmed all four exist **exclusively in `CarDD_4000/test/images`**:
  - `002728.jpg`: `in_test=True, in_val=False, in_train=False`
  - `003872.jpg`: `in_test=True, in_val=False, in_train=False`
  - `002661.jpg`: `in_test=True, in_val=False, in_train=False`
  - `002597.jpg`: `in_test=True, in_val=False, in_train=False`
- Top-level confusion matrix copies are **SHA-256 identical** to the `split="test"` validator outputs:
  - `cm_model_a_baseline.png` == `model_a_eval/confusion_matrix.png` (`A59EF2C8DC7EF60E55C0F0B1E0848C7D4FC87C85CFBF52D88C60E0E50279E881`)
  - `cm_model_b_exp04.png` == `model_b_eval/confusion_matrix.png` (`7F91FAB6D81B05EFC74EDFC801CBC04F5E0E87D09799E532276524C04360A082`)

---

## 3. Independent Dataset Verification (`CarDD_4000`)

Direct Python count over `C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000`:

| Split | Images | Label Files | Total Annotations | Matches Audit Target? |
|---|---:|---:|---:|---|
| `train` | 2,816 | 2,816 | 6,211 | Verified |
| `val` | 810 | 810 | 1,744 | Verified (NOT used in evaluation) |
| **`test`** | **374** | **374** | **785** | **PASS (exact match)** |

Per-class ground-truth count directly from `test/labels/*.txt`:
- `dent` (0): `236`
- `scratch` (1): `307`
- `crack` (2): `70`
- `glass shatter` (3): `71`
- `lamp broken` (4): `69`
- `tire flat` (5): `32`
- **Total:** `785`

---

## 4. Confusion Matrix & FP/FN Consistency Analysis (Critical Caveat)

### 4.1 Column-Sum & Indexing Proof

In Ultralytics `ConfusionMatrix.process_batch`:
- Rows (`0..5`, `6`) represent **Predicted** class (`[0..nc-1, background]`).
- Columns (`0..5`, `6`) represent **True** class (`[0..nc-1, background]`).

Direct verification on `confusion_matrix_raw` in [final_test_comparison.json](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/reports/final_test_head_to_head/final_test_comparison.json) confirms every ground-truth column sums strictly to the **`test` split's `785` annotations** (impossible if `val` with `1,744` boxes had been used):

- **Model A GT column sums:** `dent=236, scratch=307, crack=70, glass shatter=71, lamp broken=69, tire flat=32` -> **Sum = `785`** (`TP=674, FN=111`)
- **Model B GT column sums:** `dent=236, scratch=307, crack=70, glass shatter=71, lamp broken=69, tire flat=32` -> **Sum = `785`** (`TP=653, FN=132`)

Every `tp`, `fp_total`, `fp_from_background`, `fp_from_other_classes`, `fn_total`, `fn_missed_to_background`, and `fn_misclassified` in `final_test_comparison.json`, `per_class_comparison.csv`, and `FINAL_TEST_COMPARISON.md` is **100% consistent** with `confusion_matrix_raw`.

### 4.2 Why `fp_from_background` (`18,573` / `7,571`) and `CM TP` (`674` vs `653`) Look Counter-Intuitive

Inspection of Ultralytics `8.4.229` source (`DetectionValidator.update_metrics`) reveals the exact mechanism:

```python
if self.args.plots:
    self.confusion_matrix.process_batch(predn, pbatch, conf=self.args.conf)
```

Although `ConfusionMatrix.process_batch` declares a default signature parameter `conf: float = 0.25`, **`DetectionValidator.update_metrics` explicitly overrides it with `conf=self.args.conf`**. Because COCO-style mAP evaluation requires **`conf=0.001`** (`EVAL_SETTINGS["conf"]`), Ultralytics fed **every post-NMS candidate box with `conf > 0.001`** into the confusion matrix:

1. **Background FP Inflation:** At `conf > 0.001`, Model A generated `18,635` total FPs (`18,573` background, ~`49.7`/image) and Model B generated `7,614` (`7,571` background, ~`20.2`/image), mostly sub-`0.25` confidence noise.
2. **TP/FN Reversal vs PR Recall:** Because Model A outputs `~2.45x` more low-confidence speculative candidates (`0.001 <= conf < 0.25`) than Model B, extra low-confidence boxes overlapped GT annotations during greedy IoU>0.5 CM matching (`674` vs `653` CM matches). By contrast:
   - On the **PR-curve F1-optimal operating points** (`BoxF1_curve.png`: peak macro-F1 **`0.68 at conf=0.388`** for Model A; **`0.72 at conf=0.531`** for Model B), Model B beats Model A on **both Precision (`80.64%` vs `73.41%`) and Recall (`65.51%` vs `63.87%`)**.
   - At the **deployment threshold `conf=0.25`** during the `374`-image latency pass, Model B actually produced **more detections (`896` vs `854`)** than Model A.

> **Why no `audit_correction/` files were generated:** No split error or script bug was found, and re-running `val(split="test")` at a different `conf` threshold without approval could violate the instruction against tuning thresholds or running unauthorized test passes. If an operational `conf=0.25` confusion matrix plot/table is desired for publication figures alongside the `conf=0.001` mAP evaluation, it can be generated separately under `reports/final_test_head_to_head/audit_correction/` upon explicit approval.

---

## 5. Latency Benchmark Source Verification

In [scripts/run_final_test_head_to_head.py](file:///C:/Users/ansh9/.gemini/antigravity/worktrees/Claimsense%20Ai/train_cardd_damage_model/scripts/run_final_test_head_to_head.py) (line 304):
```python
test_images = sorted([p for p in TEST_IMAGES_DIR.iterdir() if p.is_file()])
print(f"\n[3/3] Benchmarking batch=1 CUDA latency across {len(test_images)} test images...")
lat_a = benchmark_batch1_latency(MODEL_A_PT, test_images)
lat_b = benchmark_batch1_latency(MODEL_B_PT, test_images)
```
- **Image Source:** `TEST_IMAGES_DIR` = `C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\images` (`374` test images).
- **Warmup & Timing:** First `10` test images (`image_paths[:10]`) warmed up CUDA, followed by `374` timed sequential `batch=1` `model.predict(..., imgsz=640, conf=0.25, iou=0.7, device=0, half=True)` calls with `torch.cuda.synchronize()`.
- **Methodological Limitation:** Model B ran immediately after Model A on the same machine, benefiting from a warmed OS disk cache (`val` fast-access logs recorded `1,700.4 MB/s` read speed for Model B vs `380.3 MB/s` for Model A). Thus Model B's slightly lower mean `batch=1` wall time (`41.85 ms` vs `43.98 ms`) includes OS caching rather than higher intrinsic compute speed (`28.4` GFLOPs vs `8.6` GFLOPs).

---

## 6. Checkpoint SHA-256 Verification

Verified directly in PowerShell (`Get-FileHash -Algorithm SHA256`), confirming zero modifications:

| Checkpoint | Expected SHA-256 | Current SHA-256 | Status |
|---|---|---|---|
| **Baseline YOLOv8n** (`runs/cardd4000/yolov8n_full/weights/best.pt`) | `B70D917C3FB00FDE5BE53516F5ADEF1CC13D77EDBFA3382FE15C26B5C679BD9E` | `B70D917C3FB00FDE5BE53516F5ADEF1CC13D77EDBFA3382FE15C26B5C679BD9E` | **PASS** |
| **EXP-04 YOLOv8s** (`runs/cardd4000/opt_exp04_n640/weights/best.pt`) | `691BE3124F59F17E621A4F35221C16386BB96D33B4E99A058611A24231DC8003` | `691BE3124F59F17E621A4F35221C16386BB96D33B4E99A058611A24231DC8003` | **PASS** |
| **Production Phase 5** (`C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt`) | `90D489E46FF8521EDFF88D522F0FEFFA164AC38A53B84700594C02A69E515565` | `90D489E46FF8521EDFF88D522F0FEFFA164AC38A53B84700594C02A69E515565` | **PASS** |

---

## 7. Research Paper Guidance: Which Numbers Are Safe to Use

| Metric Category | Safe for Research Paper? | Exact Guidance |
|---|---|---|
| **Overall & Per-Class `mAP@50`, `mAP@50–95`, `Precision`, `Recall`** | **YES — Primary Numbers** | Computed on `CarDD_4000/test` (`374` imgs, `785` instances) at standard `conf=0.001, iou=0.7`. Safe to report verbatim: EXP-04 (`80.64% P`, `65.51% R`, `71.35% mAP@50`, `56.29% mAP@50–95`) vs Baseline (`73.41% P`, `63.87% R`, `69.09% mAP@50`, `53.64% mAP@50–95`). |
| **Batch=1 FPS, Mean/Median/P95 Latency & Peak VRAM** | **YES — With Sequential-Cache Note** | Measured strictly on the `374` test images at `batch=1, conf=0.25, half=True`. Report EXP-04 (`41.85 ms` mean, `23.78 FPS`, `60.0 MiB` reserved) and Baseline (`43.98 ms` mean, `22.63 FPS`, `34.0 MiB` reserved), noting sequential filesystem cache warming when interpreting Model B's `2 ms` wall-time advantage. |
| **Normalized/Raw Confusion Matrices & `TP`/`FP`/`FN` (`conf=0.001`)** | **USE WITH EXPLICIT `conf=0.001` CAVEAT ONLY** | Strictly `test`-split data (`785` GT), **not** `val`, and accurately shows `-59.14%` suppression of ultra-low-confidence background boxes (`18,573 -> 7,571`) and `-30.6%` reduction in cross-class confusion (`62 -> 43`). **Do NOT present `18,635` / `7,614` FPs or `674` vs `653` CM TPs as deployment (`conf=0.25`) counts** without explicitly stating they come from `conf=0.001` mAP validation output. If clean operational confusion-matrix `TP`/`FP`/`FN` counts at `conf=0.25` are needed for the paper, request a dedicated `conf=0.25` confusion-matrix pass under `audit_correction/`. |
