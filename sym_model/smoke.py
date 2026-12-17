"""Offline CPU check for the optional ML environment."""

import os
import random
from importlib.metadata import version

from sym_model import SEED, seed_training


def main() -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"

    import numpy as np
    import onnx
    import onnxruntime as ort
    import torch
    from gliner2.training import GLiNER2Trainer
    from transformers import DebertaV2ForTokenClassification, ModernBertForTokenClassification

    for package in ("gliner2", "transformers", "torch", "onnx", "onnxruntime"):
        print(f"{package} {version(package)}")
    for cls in (GLiNER2Trainer, ModernBertForTokenClassification, DebertaV2ForTokenClassification):
        print(f"Imported {cls.__name__}")

    def sample():
        seed_training()
        return random.random(), np.random.random(), torch.rand(1).item()

    if sample() != sample():
        raise RuntimeError(f"Seed {SEED} did not reproduce the same samples")

    layer = torch.nn.Linear(4, 2).eval()
    inputs = torch.rand(3, 4)
    program = torch.onnx.export(layer, (inputs,), input_names=["x"], dynamo=True)
    model = program.model_proto
    onnx.checker.check_model(model)
    session = ort.InferenceSession(
        model.SerializeToString(), providers=["CPUExecutionProvider"]
    )
    (actual,) = session.run(None, {"x": inputs.numpy()})
    expected = layer(inputs).detach().numpy()
    np.testing.assert_allclose(actual, expected, atol=1e-6, rtol=0)
    print(f"Seed {SEED} reproduced. CPU linear layer matched ONNX Runtime within 1e-6.")


if __name__ == "__main__":
    main()
