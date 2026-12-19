"""Download the pinned model files into /models. Run once per machine; workers stay offline."""

import json
import sys

from huggingface_hub import snapshot_download

FILES = ["*.json", "pytorch_model.bin", "model.safetensors", "sentencepiece.bpe.model"]

with open(sys.argv[1]) as config:
    models = json.load(config)
for model in models.values():
    path = snapshot_download(
        model["name"],
        revision=model["revision"],
        allow_patterns=FILES,
        ignore_patterns=["onnx/*"],
        local_dir=f"/models/{model['name']}",
    )
    print(model["name"], path)
