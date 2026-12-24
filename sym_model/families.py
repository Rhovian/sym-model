"""Build each candidate family from its pinned assets and run it over a window.

Every model is constructed from a cached configuration at the revision
[the lock](../models.lock.toml) pins, with weights generated under the project
seed, so the architecture, the shapes, the operators and the score computation
are the family's own and nothing about extraction quality is measured. No
checkpoint is downloaded: `python -m sym_model prepare` is the only networked
step, and GLiNER2 is handed the pinned tokenizer and the bundled encoder
configuration so the library never resolves `config.model_name`.
"""

from typing import Any

from . import seed_training
from .adapters import FIXED_COUNT, AdapterError, decode_bio, span_drafts, tagger_drafts
from .projections import ORDERED_KINDS, TAGGER_LABELS
from .records import Prediction
from .tokenization import inventory, load, offsets, snapshot
from .windows import windows

#: The span score a candidate span needs to be decoded at all, which is the
#: library's own default and a separate gate from the draft threshold. Keeping
#: it there is what lets the two runtimes be compared on real output: generated
#: weights put every span score near a half, so a draft threshold applied here
#: would compare two empty passes.
SPAN_DECODE = 0.5


def configuration(held: Any, asset: str, **overrides: Any) -> Any:
    """Read one cached configuration file as a transformers config."""
    from transformers import AutoConfig

    path = held.found.get(asset)
    if path is None:
        raise AdapterError("a configuration this check needs is not cached")
    return AutoConfig.from_pretrained(str(path), local_files_only=True, **overrides)


def tagger(candidate: str) -> tuple[Any, Any]:
    """A real token classifier at this revision's configured shapes, 17 labels.

    The head is the one the family ships — `ModernBertForTokenClassification`
    inserts a prediction head, `DebertaV2ForTokenClassification` does not — so
    the graph and the operators below are the family's, not a stand-in's.
    """
    from transformers import AutoModelForTokenClassification

    held = inventory(candidate)
    tokenizer = load(held)
    config = configuration(
        held,
        "config.json",
        num_labels=len(TAGGER_LABELS),
        id2label=dict(enumerate(TAGGER_LABELS)),
        label2id={label: index for index, label in enumerate(TAGGER_LABELS)},
    )
    seed_training()
    return AutoModelForTokenClassification.from_config(config).eval(), tokenizer


def span(candidate: str) -> tuple[Any, Any]:
    """A real GLiNER2 span extractor at this revision's bundled encoder shapes.

    The pinned tokenizer and the bundled `encoder_config/config.json` are passed
    in, which is what keeps the build offline: left to itself the library
    resolves `config.model_name` and reaches for a backbone the lock does not
    pin. Passing the encoder configuration also initializes the encoder rather
    than loading published weights, so no checkpoint is fetched.
    """
    from gliner2.configuration import ExtractorConfig
    from gliner2.inference.engine import SpanExtractor

    held = inventory(candidate)
    tokenizer = load(held)
    config = ExtractorConfig.from_pretrained(str(snapshot(held) / "config.json"))
    encoder = configuration(held, "encoder_config/config.json")
    seed_training()
    return SpanExtractor(config, encoder_config=encoder, tokenizer=tokenizer).eval(), tokenizer


def schema(model: Any, descriptions: dict[str, str]) -> Any:
    """The real serialized schema for the four kinds, with their descriptions."""
    return model.create_schema().entities(
        {kind: {"description": descriptions[kind]} for kind in ORDERED_KINDS}
    )


def schema_overhead(model: Any, built: Any, text: str) -> tuple[int, int]:
    """Tokens the real prompt costs inside the window, and the note's own tokens.

    GLiNER2 assembles its model input itself, from schema tokens, `[SEP_TEXT]`
    and the note's words, and converts that list to ids directly: the tokenizer
    adds no `CLS` or `SEP` on this path at all. The overhead is therefore every
    position the batch maps to something other than the text, which is measured
    here rather than assumed. See
    [the token budget](../docs/tokenization.md#token-budget).
    """
    batch = model.processor.collate_fn_inference([(text, built.schema)], error_policy="raise")
    mapped = batch.mapped_indices[0]
    overhead = sum(segment != "text" for segment, _, _ in mapped)
    return overhead, len(mapped) - overhead


def tagger_windows(
    model: Any, tokenizer: Any, text: str, limit: int, session: Any = None
) -> tuple[list[Prediction], dict[str, int]]:
    """Decode every window of one note with the tagger, native or through a graph.

    A token covering no characters is handed to `decode_bio` as a boundary,
    which is how the model input's own special tokens leave the decoding alone.
    """
    import numpy as np
    import torch

    encode = offsets(tokenizer)
    hits: list[Prediction] = []
    counts = dict.fromkeys(("windows", "cut", "repaired", "boundaries", "unreachable", "split"), 0)
    for pane in windows(text, encode, limit):
        call = tokenizer(
            text[pane.start : pane.end],
            add_special_tokens=True,
            return_offsets_mapping=True,
            return_special_tokens_mask=True,
        )
        ids = np.asarray([call["input_ids"]], dtype=np.int64)
        mask = np.ones_like(ids)
        if session is None:
            with torch.no_grad():
                logits = model(
                    input_ids=torch.from_numpy(ids), attention_mask=torch.from_numpy(mask)
                ).logits.numpy()
        else:
            (logits,) = session.run(None, {"input_ids": ids, "attention_mask": mask})
        probabilities = _softmax(logits[0])
        marks = [
            (0, 0) if special else (int(first), int(stop))
            for special, (first, stop) in zip(
                call["special_tokens_mask"], call["offset_mapping"], strict=True
            )
        ]
        read = decode_bio(probabilities.argmax(-1).tolist(), probabilities.max(-1).tolist(), marks)
        drafts = tagger_drafts(pane, text, read)
        hits += drafts.hits
        counts["windows"] += 1
        counts["cut"] += pane.cut
        counts["repaired"] += read.repaired
        counts["boundaries"] += read.boundaries
        counts["unreachable"] += drafts.unreachable
        counts["split"] += drafts.split
    return hits, counts


def _softmax(logits: Any) -> Any:
    import numpy as np

    shifted = logits - logits.max(axis=-1, keepdims=True)
    exponentiated = np.exp(shifted)
    return exponentiated / exponentiated.sum(axis=-1, keepdims=True)


def span_windows(
    model: Any,
    built: Any,
    text: str,
    limit: int,
    sessions: tuple[Any, Any] | None = None,
) -> tuple[list[Prediction], dict[str, int]]:
    """Score every window of one note with the span family, count pinned to one.

    The library's own preprocessing, pooling, span scoring and span decoding
    run; only the structural count is this project's. The encoder and the span
    scorer are the two tensor stages, so a graph run substitutes exactly those.
    """
    import numpy as np
    import torch
    from gliner2.inference.candidate_decoder import finalize_spans

    encode = offsets(model.processor.tokenizer)
    hits: list[Prediction] = []
    counts = dict.fromkeys(
        ("windows", "cut", "unreachable", "split", "count_zero", "count_other"), 0
    )
    for pane in windows(text, encode, limit):
        slice_text = text[pane.start : pane.end]
        batch = model.processor.collate_fn_inference(
            [(slice_text, built.schema)], error_policy="raise"
        )
        hidden = None
        if sessions is not None:
            (states,) = sessions[0].run(
                None,
                {
                    "input_ids": batch.input_ids.numpy(),
                    "attention_mask": batch.attention_mask.numpy(),
                },
            )
            hidden = [torch.from_numpy(states[0, : int(batch.attention_mask[0].sum())])]
        with torch.no_grad():
            token_embs, schema_embs = model.processor.extract_embeddings_from_batch(
                model.encode_tokens(batch, hidden), batch.input_ids, batch
            )
            embs = torch.stack(schema_embs[0][0])
            predicted = int(model.count_pred(embs[0:1]).argmax(-1).item())
            queries = model.count_embed(embs[1:], FIXED_COUNT)[:1]
            flat = queries.reshape(-1, queries.shape[-1])
            tokens, length = token_embs[0], len(token_embs[0])
            if sessions is None:
                logits = model._compute_span_scores_core(
                    tokens.unsqueeze(0), flat.unsqueeze(0), torch.tensor([length]), True
                )[0]
            else:
                (scored,) = sessions[1].run(
                    None,
                    {
                        "tokens": tokens.unsqueeze(0).numpy(),
                        "queries": flat.unsqueeze(0).numpy(),
                        "text_len": np.asarray([length], dtype=np.int64),
                    },
                )
                logits = torch.from_numpy(scored)[0]
            scores = torch.sigmoid(logits)
        counts["count_zero"] += predicted <= 0
        counts["count_other"] += predicted != FIXED_COUNT
        found: dict[str, list[dict[str, float]]] = {}
        for index, kind in enumerate(ORDERED_KINDS):
            spans = finalize_spans(
                model._find_spans(
                    scores[index],
                    SPAN_DECODE,
                    length,
                    slice_text,
                    batch.start_mappings[0],
                    batch.end_mappings[0],
                )
            )
            found[kind] = [
                {"start": start, "end": stop, "confidence": confidence}
                for _, confidence, start, stop in spans
            ]
        drafts = span_drafts(pane, text, found)
        hits += drafts.hits
        counts["windows"] += 1
        counts["cut"] += pane.cut
        counts["unreachable"] += drafts.unreachable
        counts["split"] += drafts.split
    return hits, counts
