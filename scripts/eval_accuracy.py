"""Accuracy & throughput evaluation harness for DTC Site Intelligence.

Runs the *same* detector the application uses (via ``DetectorPool``) over a video/webcam
source and reports honest, reproducible numbers you can put in a proposal:

- throughput: decode time, inference time, effective inference FPS
- per-class detection statistics (count, mean/max confidence)
- optional count accuracy (MAE) against a ground-truth labels CSV

Labels CSV (optional), header required::

    frame,class,expected_count
    0,person,3
    0,car,1
    15,person,2

``frame`` is the 0-based index of the *processed* frame counter (i.e. after applying --stride).

Examples
--------
    python scripts/eval_accuracy.py --source data/demo/bus_pan.mp4 --frames 120
    python scripts/eval_accuracy.py --source "C:\\footage\\gate.mp4" --labels labels.csv --out data/eval/gate.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2

# Allow running as `python scripts/eval_accuracy.py` from the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from vision.detector import DetectorPool, resolve_source  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="data/demo/bus_pan.mp4", help="Video file, webcam index, or RTSP URL")
    parser.add_argument("--frames", type=int, default=120, help="Max processed frames (0 = until source ends)")
    parser.add_argument("--stride", type=int, default=1, help="Process every Nth decoded frame")
    parser.add_argument("--model", default="yolov8n.pt", help="Detector weights")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument("--conf", type=float, default=0.35, help="Confidence threshold")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference input size")
    parser.add_argument("--labels", default=None, help="Optional ground-truth CSV (frame,class,expected_count)")
    parser.add_argument("--out", default=None, help="Optional path to write a JSON report")
    return parser.parse_args()


def load_labels(path: str) -> dict[tuple[int, str], int]:
    labels: dict[tuple[int, str], int] = {}
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            frame = int(row["frame"])
            cls = row["class"].strip()
            labels[(frame, cls)] = int(row["expected_count"])
    return labels


def main() -> int:
    args = parse_args()

    settings = Settings(
        yolo_model=args.model,
        device=args.device,
        confidence=max(0.05, min(0.95, args.conf)),
        inference_size=max(320, min(1280, args.imgsz)),
    )
    pool = DetectorPool(settings)

    capture = cv2.VideoCapture(resolve_source(args.source))
    if not capture.isOpened():
        print(f"ERROR: could not open source: {args.source}", file=sys.stderr)
        return 2

    labels = load_labels(args.labels) if args.labels else {}

    class_count: dict[str, int] = defaultdict(int)
    class_conf_sum: dict[str, float] = defaultdict(float)
    class_conf_max: dict[str, float] = defaultdict(float)

    decoded = 0
    processed = 0
    decode_time = 0.0
    infer_time = 0.0
    total_start = time.perf_counter()

    # Warm up the model so the first-frame load cost is not counted as inference.
    warm_ok, warm_frame = capture.read()
    if warm_ok:
        pool.detect(warm_frame)
        decoded += 1

    while True:
        if args.frames and processed >= args.frames:
            break

        t0 = time.perf_counter()
        ok, frame = capture.read()
        decode_time += time.perf_counter() - t0
        if not ok or frame is None:
            break
        decoded += 1
        if args.stride > 1 and (decoded % args.stride) != 0:
            continue

        t1 = time.perf_counter()
        detections = pool.detect(frame)
        infer_time += time.perf_counter() - t1
        processed += 1

        for detection in detections:
            class_count[detection.label] += 1
            class_conf_sum[detection.label] += float(detection.confidence)
            class_conf_max[detection.label] = max(class_conf_max[detection.label], float(detection.confidence))

    capture.release()
    wall = time.perf_counter() - total_start

    runtime = pool.describe()
    if runtime["detector"] == "hog-fallback":
        print("WARNING: YOLO failed to load; results are from the HOG fallback detector.\n", file=sys.stderr)

    infer_fps = processed / infer_time if infer_time > 0 else 0.0
    decode_ms = (decode_time / max(1, decoded)) * 1000
    infer_ms = (infer_time / processed) * 1000 if processed else 0.0

    # ---- optional count accuracy (MAE) -------------------------------------
    labels_evaluated = 0
    abs_error = 0.0
    per_class_error: dict[str, list[float]] = defaultdict(list)
    if labels:
        # Re-decode to obtain per-processed-frame counts for labeled frames only.
        capture = cv2.VideoCapture(resolve_source(args.source))
        decoded2 = 0
        processed2 = 0
        while True:
            if args.frames and processed2 >= args.frames:
                break
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            decoded2 += 1
            if args.stride > 1 and (decoded2 % args.stride) != 0:
                continue
            frame_index = processed2
            processed2 += 1
            expected_here = {cls: exp for (f, cls), exp in labels.items() if f == frame_index}
            if not expected_here:
                continue
            detections = pool.detect(frame)
            observed: dict[str, int] = defaultdict(int)
            for detection in detections:
                observed[detection.label] += 1
            for cls, exp in expected_here.items():
                err = abs(observed.get(cls, 0) - exp)
                abs_error += err
                per_class_error[cls].append(err)
                labels_evaluated += 1
        capture.release()

    # ---- report -------------------------------------------------------------
    print("=" * 58)
    print("DTC Accuracy & Throughput Evaluation")
    print("=" * 58)
    print(f"source        : {args.source}")
    print(f"detector      : {runtime['detector']}  device={runtime['device']}")
    print(f"frames        : decoded={decoded}  processed={processed}  stride={args.stride}")
    print(f"decode        : {decode_ms:.2f} ms/frame")
    print(f"inference     : {infer_ms:.2f} ms/frame  -> {infer_fps:.1f} inferences/sec")
    print(f"wall time     : {wall:.2f} s")
    print("-" * 58)
    if class_count:
        print(f"{'class':<18}{'count':>8}{'mean conf':>12}{'max conf':>11}")
        for cls in sorted(class_count):
            mean_conf = class_conf_sum[cls] / class_count[cls]
            print(f"{cls:<18}{class_count[cls]:>8}{mean_conf:>12.3f}{class_conf_max[cls]:>11.3f}")
    else:
        print("No detections above threshold.")
    print("-" * 58)

    mae = None
    if labels_evaluated:
        mae = abs_error / labels_evaluated
        print(f"label checks  : {labels_evaluated}   count MAE = {mae:.2f}")
        for cls in sorted(per_class_error):
            errors = per_class_error[cls]
            print(f"  {cls:<16} MAE={sum(errors) / len(errors):.2f}  (n={len(errors)})")
    elif labels:
        print("Labels provided but no labeled processed frames matched.")
    else:
        print("No --labels file supplied; reporting throughput + class stats only.")

    if args.out:
        report = {
            "source": args.source,
            "detector": runtime["detector"],
            "device": runtime["device"],
            "model": args.model,
            "confidence_threshold": settings.confidence,
            "inference_size": settings.inference_size,
            "stride": args.stride,
            "frames": {"decoded": decoded, "processed": processed},
            "timing": {
                "decode_ms_per_frame": round(decode_ms, 3),
                "inference_ms_per_frame": round(infer_ms, 3),
                "inferences_per_sec": round(infer_fps, 3),
                "wall_time_s": round(wall, 3),
            },
            "classes": {
                cls: {
                    "count": class_count[cls],
                    "mean_confidence": round(class_conf_sum[cls] / class_count[cls], 4),
                    "max_confidence": round(class_conf_max[cls], 4),
                }
                for cls in class_count
            },
            "count_accuracy": (
                {
                    "checks": labels_evaluated,
                    "mae": round(mae, 4),
                    "per_class_mae": {
                        cls: round(sum(v) / len(v), 4) for cls, v in per_class_error.items()
                    },
                }
                if mae is not None
                else None
            ),
        }
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"JSON report   : {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
