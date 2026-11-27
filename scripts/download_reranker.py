"""Download official bge-reranker-base ONNX and build a local dynamic INT8 model.

Run after installing the one-time build dependency:
    ./py312env/bin/python -m pip install -r scripts/requirements-reranker.txt
    ./py312env/bin/python scripts/download_reranker.py
"""

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from huggingface_hub import hf_hub_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.shape_inference import quant_pre_process


REPO_ID = "BAAI/bge-reranker-base"
REVISION = "580465186bcc87f862a9b2f9003d720af2377980"
FILES = (
    "config.json",
    "sentencepiece.bpe.model",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "onnx/model.onnx",
)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file_obj:
        for block in iter(lambda: file_obj.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_model(output_dir, force=False):
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    int8_path = output_dir / "model_int8.onnx"
    if int8_path.exists() and not force:
        raise FileExistsError(f"{int8_path} already exists; use --force to rebuild")

    endpoint = os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    temp_dir = output_dir.parent / ".download_cache"
    temp_dir.mkdir(parents=True, exist_ok=True)
    lock_path = temp_dir / "build.lock"
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError(f"another model build is running: {lock_path}")
    os.close(lock_fd)
    preprocessed_model = temp_dir / "model_preprocessed.onnx"
    quantized_model = temp_dir / "model_int8.onnx"
    try:
        for filename in FILES:
            print(f"downloading {filename} ...", flush=True)
            hf_hub_download(
                repo_id=REPO_ID,
                filename=filename,
                revision=REVISION,
                local_dir=temp_dir,
                endpoint=endpoint,
            )

        source_model = temp_dir / "onnx" / "model.onnx"
        print("preprocessing ONNX graph ...", flush=True)
        # This pinned XLM-R graph is not supported by ORT symbolic shape inference
        # ("Incomplete symbolic shape inference"); standard ONNX shape inference is verified.
        quant_pre_process(
            str(source_model),
            str(preprocessed_model),
            skip_optimization=False,
            skip_symbolic_shape=True,
        )
        print("quantizing dynamic QInt8 ...", flush=True)
        quantize_dynamic(
            model_input=str(preprocessed_model),
            model_output=str(quantized_model),
            per_channel=True,
            reduce_range=True,
            weight_type=QuantType.QInt8,
        )

        for filename in FILES[:-1]:
            shutil.copy2(temp_dir / filename, output_dir / filename)
        shutil.move(str(quantized_model), int8_path)
        manifest = {
            "repo_id": REPO_ID,
            "revision": REVISION,
            "source_file": "onnx/model.onnx",
            "source_sha256": _sha256(source_model),
            "model_file": int8_path.name,
            "model_sha256": _sha256(int8_path),
            "quantization": "ONNX Runtime dynamic QInt8, per-channel, reduce-range",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        with open(output_dir / "manifest.json", "w", encoding="utf-8") as file_obj:
            json.dump(manifest, file_obj, ensure_ascii=False, indent=2)
            file_obj.write("\n")
    finally:
        for path in (preprocessed_model, quantized_model):
            if path.exists():
                path.unlink()
        if lock_path.exists():
            lock_path.unlink()
    return int8_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        default=Path(__file__).resolve().parent.parent / "reranker_models" / "bge-reranker-base",
        type=Path,
        help="final INT8 model directory",
    )
    parser.add_argument("--force", action="store_true", help="replace an existing INT8 model")
    args = parser.parse_args()
    path = build_model(args.output_dir, force=args.force)
    print(f"INT8 model ready: {path}")


if __name__ == "__main__":
    main()
