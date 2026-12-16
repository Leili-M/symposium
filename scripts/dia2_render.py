"""Render dialogue chunks with Dia2 (Nari Labs, Apache 2.0).

This script runs inside Dia2's own environment (Python 3.13, CUDA PyTorch), not in the
Symposium environment; the Voice agent starts it as a subprocess with a job file:

    {"model": "nari-labs/Dia2-1B", "device": "cuda", "cfg": 6.0, "temperature": 0.8,
     "top_k": 50, "seed": 1, "cuda_graph": false,
     "prefix_speaker_1": ".../host.wav", "prefix_speaker_2": ".../expert.wav",
     "chunks": [{"text": "[S1] ... [S2] ...", "out": ".../chunk_01.wav"}]}

Each chunk is written as a 24 kHz WAV plus `<out>.words.json` with [word, start_s] pairs.
A prefix WAV comes with `<prefix>.json` holding [[word, start_s, end_s], ...], so Dia2
does not need Whisper to transcribe it.

The weights are kept in bfloat16 and copied one tensor at a time, so the 1B model fits a
4 GB graphics card and loading does not exhaust the Windows paging file.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import dia2.runtime.context as ctx
import dia2.runtime.voice_clone as vc
import numpy as np
import torch
import torch.nn.functional as F
from dia2 import Dia2, GenerationConfig, SamplingConfig
from torch import nn

KINDS = {"F32": np.float32, "F16": np.float16, "I64": np.int64}


def load_by_tensor(model, filename, device="cpu"):
    """Copy one tensor at a time from the safetensors file into the model."""
    state = model.state_dict()
    with open(filename, "rb") as f:
        n = int.from_bytes(f.read(8), "little")
        head = json.loads(f.read(n))
    seen = set()
    for key, info in head.items():
        if key == "__metadata__" or key not in state:
            continue
        if info["dtype"] not in KINDS:
            raise RuntimeError(f"unsupported tensor type {info['dtype']} for {key}")
        b, e = info["data_offsets"]
        kind = KINDS[info["dtype"]]
        raw = np.fromfile(filename, dtype=kind, count=(e - b) // np.dtype(kind).itemsize, offset=8 + n + b)
        state[key].copy_(torch.from_numpy(raw).view(info["shape"]))
        seen.add(key)
    missing = sorted(set(state) - seen)
    if missing:
        raise RuntimeError(f"{len(missing)} model tensors missing from {filename}: {missing[:5]}")


def use_small_weights() -> None:
    """Build Linear and Embedding layers in bfloat16 (the default build is float32)."""
    real = ctx.Dia2Model
    nn.Linear.forward = lambda self, x: F.linear(x.to(self.weight.dtype), self.weight, self.bias)

    def small_model(config, precision, device=None):
        linear, embedding = nn.Linear.__init__, nn.Embedding.__init__
        nn.Linear.__init__ = lambda self, *p, **k: linear(self, *p, **{"dtype": torch.bfloat16, **k})
        nn.Embedding.__init__ = lambda self, *p, **k: embedding(self, *p, **{"dtype": torch.bfloat16, **k})
        try:
            return real(config, precision, device=device)
        finally:
            nn.Linear.__init__, nn.Embedding.__init__ = linear, embedding

    ctx.Dia2Model = small_model


def words_from_json(path, device, language=None):
    data = json.loads(Path(path).with_suffix(".json").read_text(encoding="utf-8"))
    return [vc.WhisperWord(*w) for w in data]


def main(job_path: str) -> None:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    ctx.load_file_into_model = load_by_tensor
    vc.transcribe_words = words_from_json
    device = job.get("device", "cuda")
    if device == "cuda" and not torch.cuda.is_available():
        device = "cpu"
    if device == "cuda":
        use_small_weights()
    t0 = time.time()
    dia = Dia2.from_repo(job.get("model", "nari-labs/Dia2-1B"), device=device, dtype="bfloat16")
    dia._ensure_runtime()
    print(f"loaded in {time.time() - t0:.0f} s on {device}", flush=True)
    sampling = SamplingConfig(temperature=job.get("temperature", 0.8), top_k=job.get("top_k", 50))
    config = GenerationConfig(
        text=sampling,
        audio=sampling,
        cfg_scale=job.get("cfg", 6.0),
        use_cuda_graph=bool(job.get("cuda_graph", False)) and device == "cuda",
    )
    prefixes = {k: job[k] for k in ("prefix_speaker_1", "prefix_speaker_2") if job.get(k)}
    for i, chunk in enumerate(job["chunks"], 1):
        torch.manual_seed(job.get("seed", 1) + i)
        t1 = time.time()
        result = dia.generate(chunk["text"], config=config, output_wav=chunk["out"], **prefixes)
        seconds = result.waveform.shape[-1] / result.sample_rate
        words = [[w, float(t)] for w, t in result.timestamps]
        Path(chunk["out"]).with_suffix(".words.json").write_text(json.dumps(words), encoding="utf-8")
        print(
            f"chunk {i}/{len(job['chunks'])}: {seconds:.1f} s audio in {time.time() - t1:.0f} s", flush=True
        )


if __name__ == "__main__":
    main(sys.argv[1])
