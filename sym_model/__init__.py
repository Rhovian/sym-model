"""Shared settings for the Sym extractor experiments."""

import tomllib
from pathlib import Path

with (Path(__file__).resolve().parents[1] / "models.lock.toml").open("rb") as f:
    _lock = tomllib.load(f)

SEED = _lock["seed"]
REFERENCE = _lock["reference"]
CANDIDATES = _lock["candidates"]


def seed_training() -> None:
    """Seed Python, NumPy and PyTorch before creating a model or sampler."""
    from transformers import set_seed

    set_seed(SEED)
