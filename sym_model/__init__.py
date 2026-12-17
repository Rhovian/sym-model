"""Shared settings for the Sym extractor experiments."""

import tomllib
from pathlib import Path
from typing import Literal, TypedDict


class Candidate(TypedDict):
    family: Literal["gliner2", "tagger"]
    revision: str
    window: int


with (Path(__file__).resolve().parents[1] / "models.lock.toml").open("rb") as f:
    _lock = tomllib.load(f)

SEED: int = _lock["seed"]
REFERENCE: str = _lock["reference"]
CANDIDATES: dict[str, Candidate] = _lock["candidates"]


def seed_training() -> None:
    """Seed Python, NumPy and PyTorch before creating a model or sampler."""
    from transformers import set_seed

    set_seed(SEED)
