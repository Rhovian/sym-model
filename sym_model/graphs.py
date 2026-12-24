"""Export both adapter families to CPU graphs and compare them with the native run.

One graph per tensor stage, on the project's own `dynamo=True` path, with
dynamic axes so a single artifact serves every window length. Nothing here
decides anything about a candidate: it exports what [`cpu`](cpu.py) built from
the pinned configurations and reports how far the two runtimes are apart.
"""

import time
from collections.abc import Sequence
from typing import Any

from .adapters import FIXED_COUNT
from .projections import ORDERED_KINDS

#: The opset every graph here is exported at, and the exporter it uses. The
#: project's own export path is `dynamo=True`; the legacy exporter is not used.
OPSET = 18


def exported(
    module: Any, example: tuple[Any, ...], names: Sequence[str], dynamic: dict[str, Any]
) -> tuple[Any, dict[str, Any]]:
    """Export one module to ONNX on the project's own `dynamo=True` path.

    Dynamic axes are declared so one graph serves every window length, which is
    the only way a single exported artifact can read both a one-sentence note
    and a long one.
    """
    import onnx
    import torch

    start = time.perf_counter()
    program = torch.onnx.export(
        module,
        example,
        input_names=list(names),
        output_names=["output"],
        opset_version=OPSET,
        dynamo=True,
        dynamic_shapes=dynamic,
        # The exporter's progress goes to stdout, which is where this module's
        # own aggregate report goes. Silence it so the report stays readable.
        verbose=False,
    )
    seconds = time.perf_counter() - start
    graph = program.model_proto
    onnx.checker.check_model(graph)
    operators = sorted({node.op_type for node in graph.graph.node})
    return graph, {
        "export_seconds": round(seconds, 3),
        "operators": operators,
        "operator_count": len(operators),
        "outputs": [
            onnx.TensorProto.DataType.Name(output.type.tensor_type.elem_type)
            for output in graph.graph.output
        ],
    }


def session(graph: Any) -> Any:
    """One CPU inference session over an exported graph."""
    import onnxruntime as ort

    return ort.InferenceSession(graph.SerializeToString(), providers=["CPUExecutionProvider"])


def tagger_graph(model: Any, tokenizer: Any, limit: int) -> tuple[Any, dict[str, Any]]:
    """Export the token classifier with a dynamic sequence length."""
    import torch

    ids = torch.tensor([tokenizer("Tea, no chest pain.")["input_ids"]])
    mask = torch.ones_like(ids)
    length = torch.export.Dim("sequence", min=2, max=limit)
    return exported(
        model,
        (ids, mask),
        ("input_ids", "attention_mask"),
        {"input_ids": {1: length}, "attention_mask": {1: length}},
    )


def span_graphs(model: Any, tokenizer: Any) -> tuple[tuple[Any, Any], dict[str, Any]]:
    """Export the span family's two tensor stages: the encoder and the scorer.

    The library exposes exactly this seam — `encode_tokens` accepts an engine's
    own encoder output — so the graphs substitute for the stages they replace
    without the schema assembly, the pooling or the span decoding changing.
    """
    import torch

    hidden = model.hidden_size

    # `torch.*` is `follow_imports = "skip"` so the ml extra stays optional, which
    # makes `Module` `Any` and strict mode refuse the subclass. Both wrappers are
    # real `nn.Module`s at runtime; only the stub is missing.
    class Encoder(torch.nn.Module):  # type: ignore[misc]
        def __init__(self, encoder: Any) -> None:
            super().__init__()
            self.encoder = encoder

        def forward(self, input_ids: Any, attention_mask: Any) -> Any:
            return self.encoder(
                input_ids=input_ids, attention_mask=attention_mask
            ).last_hidden_state

    class Scorer(torch.nn.Module):  # type: ignore[misc]
        def __init__(self, extractor: Any) -> None:
            super().__init__()
            self.extractor = extractor

        def forward(self, tokens: Any, queries: Any, text_len: Any) -> Any:
            return self.extractor._compute_span_scores_core(tokens, queries, text_len, True)

    ids = torch.tensor([tokenizer("Tea, no chest pain.")["input_ids"]])
    mask = torch.ones_like(ids)
    sequence = torch.export.Dim("sequence", min=2, max=512)
    encoder, encoder_facts = exported(
        Encoder(model.encoder).eval(),
        (ids, mask),
        ("input_ids", "attention_mask"),
        {"input_ids": {1: sequence}, "attention_mask": {1: sequence}},
    )
    words = torch.export.Dim("words", min=2, max=512)
    tokens = torch.randn(1, 12, hidden)
    queries = torch.randn(1, len(ORDERED_KINDS), hidden)
    scorer, scorer_facts = exported(
        Scorer(model).eval(),
        (tokens, queries, torch.tensor([12])),
        ("tokens", "queries", "text_len"),
        {"tokens": {1: words}, "queries": {}, "text_len": {}},
    )
    return (encoder, scorer), {"encoder": encoder_facts, "scorer": scorer_facts}


#: Two invented inputs of different length, so the numeric comparison below
#: exercises the dynamic axis rather than one shape the graph was traced on.
AGREEMENT_CASES = ("Tea, no chest pain.", "I had tea and toast, then a mild headache. " * 6)

#: How long a tagger's third comparison input may get. Measured once, a whole
#: 8,192-position window cost about ten gigabytes, because the native model, the
#: exported graph's own copy of the weights and the runtime's activations are
#: all resident at once, and that is slow enough to make the opt-in check
#: impractical. Capping here means only a candidate whose budget is under the
#: cap is compared at a whole window; the one full-window measurement is
#: recorded in docs/adapters.md instead.
AGREEMENT_LIMIT = 2048


def difference(native: Any, graph: Any) -> dict[str, Any]:
    """How far apart two runs of one stage are, position for position.

    The span scorer masks invalid spans to negative infinity, so a plain
    subtraction is not a number there. Masked positions are counted and compared
    as a set instead: a runtime that masked a different span is a fault the
    arithmetic would have hidden behind a `nan`.
    """
    import numpy as np

    first, second = np.asarray(native, dtype=np.float64), np.asarray(graph, dtype=np.float64)
    if first.shape != second.shape:
        # The shape mismatch is the finding; a consumer still reads every key.
        return {
            "shapes_agree": False,
            "positions": int(first.size),
            "masked_positions": int((~np.isfinite(first)).sum()),
            "masked_apart": None,
            "max_abs_difference": None,
        }
    live = np.isfinite(first) & np.isfinite(second)
    return {
        "shapes_agree": True,
        "positions": int(first.size),
        "masked_positions": int((~np.isfinite(first)).sum()),
        "masked_apart": int((np.isfinite(first) != np.isfinite(second)).sum()),
        "max_abs_difference": float(np.abs(first[live] - second[live]).max())
        if live.any()
        else None,
    }


def tagger_agreement(model: Any, tokenizer: Any, live: Any, limit: int) -> dict[str, Any]:
    """Compare the classifier's own logits with the graph's, at three lengths.

    The third is a long input, capped at `AGREEMENT_LIMIT`, so it is a whole
    window only for a candidate whose budget is under that cap. Nothing is
    decoded from it: it exists so the dynamic axis is exercised well past the
    shape the graph was traced on, which the case sweep does not reach.
    """
    import numpy as np
    import torch

    found = {}
    reach = min(limit, AGREEMENT_LIMIT)
    for index, text in enumerate((*AGREEMENT_CASES, AGREEMENT_CASES[1] * 130)):
        encoded = tokenizer(text)["input_ids"]
        ids = np.asarray([encoded[:reach]], dtype=np.int64)
        mask = np.ones_like(ids)
        with torch.no_grad():
            native = model(
                input_ids=torch.from_numpy(ids), attention_mask=torch.from_numpy(mask)
            ).logits.numpy()
        (graph,) = live.run(None, {"input_ids": ids, "attention_mask": mask})
        found[f"logits_{index}_at_{ids.shape[1]}_tokens"] = difference(native, graph)
    return found


def span_agreement(model: Any, built: Any, graphs: tuple[Any, Any]) -> dict[str, Any]:
    """Compare both span-family stages with their graphs, at two lengths each.

    Two, not the tagger's three: this family's budget is 512 positions, so the
    second length already exercises the dynamic axis across most of it and no
    cap applies.
    """
    import numpy as np
    import torch

    found = {}
    for text in AGREEMENT_CASES:
        batch = model.processor.collate_fn_inference([(text, built.schema)], error_policy="raise")
        ids = batch.input_ids.numpy()
        mask = batch.attention_mask.numpy()
        with torch.no_grad():
            native_states = model.encoder(
                input_ids=batch.input_ids, attention_mask=batch.attention_mask
            ).last_hidden_state.numpy()
        (graph_states,) = graphs[0].run(None, {"input_ids": ids, "attention_mask": mask})
        found[f"encoder_at_{ids.shape[1]}_tokens"] = difference(native_states, graph_states)
        with torch.no_grad():
            token_embs, schema_embs = model.processor.extract_embeddings_from_batch(
                torch.from_numpy(native_states), batch.input_ids, batch
            )
            embs = torch.stack(schema_embs[0][0])
            queries = model.count_embed(embs[1:], FIXED_COUNT)[:1]
            flat = queries.reshape(-1, queries.shape[-1]).unsqueeze(0)
            tokens = token_embs[0].unsqueeze(0)
            length = torch.tensor([tokens.shape[1]])
            native_scores = model._compute_span_scores_core(tokens, flat, length, True).numpy()
        (graph_scores,) = graphs[1].run(
            None,
            {
                "tokens": tokens.numpy(),
                "queries": flat.numpy(),
                "text_len": length.numpy().astype(np.int64),
            },
        )
        found[f"scorer_at_{tokens.shape[1]}_words"] = difference(native_scores, graph_scores)
    return found
