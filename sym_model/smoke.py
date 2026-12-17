"""Exercise one miniature token classifier entirely on CPU without Hub access."""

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
    from transformers import (
        DebertaV2ForTokenClassification,
        ModernBertConfig,
        ModernBertForTokenClassification,
    )

    for package in ("gliner2", "transformers", "torch", "onnx", "onnxruntime"):
        print(f"{package} {version(package)}")
    for cls in (GLiNER2Trainer, ModernBertForTokenClassification, DebertaV2ForTokenClassification):
        print(f"Imported {cls.__name__}")

    def sample() -> tuple[float, float, float]:
        seed_training()
        return random.random(), np.random.random(), torch.rand(1).item()

    if sample() != sample():
        raise RuntimeError(f"Seed {SEED} did not reproduce the same samples")

    # Exercise the real classifier API without downloading a checkpoint or tokenizer.
    config = ModernBertConfig(
        vocab_size=32,
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=2,
        num_attention_heads=4,
        max_position_embeddings=32,
        local_attention=8,
        pad_token_id=0,
        bos_token_id=1,
        eos_token_id=2,
        cls_token_id=1,
        sep_token_id=2,
        num_labels=17,
        attn_implementation="eager",
    )
    model = ModernBertForTokenClassification(config).train()
    ids = torch.tensor([[1, 3, 4, 5, 2, 0]])
    mask = ids.ne(0).long()
    labels = torch.tensor([[-100, 0, 1, 2, -100, -100]])
    optimizer = torch.optim.SGD(model.parameters(), lr=0.01)
    loss = model(input_ids=ids, attention_mask=mask, labels=labels).loss
    if not torch.isfinite(loss):
        raise RuntimeError("Non-finite token classification loss")
    loss.backward()
    optimizer.step()
    model.eval()
    with torch.no_grad():
        expected = model(input_ids=ids, attention_mask=mask).logits.numpy()
    if expected.shape != (1, 6, 17) or not np.isfinite(expected).all():
        raise RuntimeError("Invalid classifier output")

    program = torch.onnx.export(
        model,
        (ids, mask),
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamo=True,
    )
    graph = program.model_proto
    onnx.checker.check_model(graph)
    session = ort.InferenceSession(graph.SerializeToString(), providers=["CPUExecutionProvider"])
    (actual,) = session.run(None, {"input_ids": ids.numpy(), "attention_mask": mask.numpy()})
    np.testing.assert_allclose(actual, expected, atol=1e-4, rtol=0)
    print(f"Seed {SEED} reproduced. Tiny ModernBERT trained one step and matched ONNX within 1e-4.")


if __name__ == "__main__":
    main()
