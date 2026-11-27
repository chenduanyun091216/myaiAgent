"""Evaluate labeled reranker pairs and print a model-bound abstention calibration."""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import config
from models.llm.reranker import _get_reranker


def _metrics(rows, threshold):
    tp = sum(row["label"] == 1 and row["score"] >= threshold for row in rows)
    fp = sum(row["label"] == 0 and row["score"] >= threshold for row in rows)
    fn = sum(row["label"] == 1 and row["score"] < threshold for row in rows)
    tn = sum(row["label"] == 0 and row["score"] < threshold for row in rows)
    return {
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "true_negative": tn,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "dataset",
        help="当前部署域的已标注 JSON 数据集路径",
    )
    args = parser.parse_args()
    rows = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    reranker = _get_reranker()
    for row in rows:
        row["score"] = reranker.score(row["query"], [row["document"]])[0]

    calibration_rows = [row for row in rows if row.get("split") == "calibration"]
    validation_rows = [row for row in rows if row.get("split") == "validation"]
    max_negative = max(row["score"] for row in calibration_rows if row["label"] == 0)
    threshold = math.nextafter(max_negative, math.inf)
    manifest = json.loads(
        (Path(config.RERANK_MODEL_DIR) / "manifest.json").read_text(encoding="utf-8")
    )
    result = {
        "model_file": config.RERANK_MODEL_FILE,
        "model_sha256": manifest["model_sha256"],
        "dataset": args.dataset,
        "objective": "prefer_precision_for_abstention",
        "min_score": threshold,
        "calibration": _metrics(calibration_rows, threshold),
        "validation": _metrics(validation_rows, threshold),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
