"""B3 preparation from approved local data. Torch is loaded only on explicit construction."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .baselines import _training
from .corpus import ApprovedSplit, DatasetRow

PAD, UNK, MASK = 0, 1, 2
_TOKEN = re.compile(r"\w+(?:['’]\w+)*|[^\w\s]", re.UNICODE)


def _tokens(text: str):
    return [(unicodedata.normalize("NFKC", match[0]).casefold(), match.start(), match.end())
            for match in _TOKEN.finditer(text)]


@dataclass(frozen=True)
class Encoding:
    ids: tuple[int, ...]
    spans: tuple[tuple[int, int], ...]
    tags: tuple[int, ...]


@dataclass(frozen=True)
class NeuralInput:
    vocabulary: Mapping[str, int]
    intent_ids: Mapping[str, int]
    bio: Mapping[str, int]
    seq_limit: int

    def encode(self, row: DatasetRow, *, annotate: bool = True) -> Encoding:
        tokens = _tokens(row.text)
        kept = tokens[:self.seq_limit]
        spans = tuple((a, b) for _, a, b in kept)
        if not spans:
            raise ValueError("b3_empty_utterance")
        labels = [0] * len(spans)
        if annotate:
            for slot, start, end, _, _ in row.slots:
                inside = [index for index, (a, b) in enumerate(spans) if start <= a < b <= end]
                if not inside or spans[inside[0]][0] != start or spans[inside[-1]][1] != end:
                    raise ValueError("b3_slot_not_aligned_or_truncated")
                if any(labels[index] for index in inside) or f"B-{slot}" not in self.bio:
                    raise ValueError("b3_slot_label_unknown_or_overlap")
                labels[inside[0]] = self.bio[f"B-{slot}"]
                for index in inside[1:]:
                    labels[index] = self.bio[f"I-{slot}"]
        return Encoding(tuple(self.vocabulary.get(word, UNK) for word, _, _ in kept), spans, tuple(labels))


def prepare_neural_input(train: ApprovedSplit, validation: ApprovedSplit, *, vocab_limit: int = 4096,
                         seq_limit: int = 96) -> NeuralInput:
    labeled = _training(train, {"labeled"})
    allowed = _training(train, {"labeled", "unlabeled"})
    if type(validation) is not ApprovedSplit or validation.name != "validation" or not validation.source_manifests:
        raise ValueError("requires_approved_validation_split")
    if {row.group_id for row in allowed} & {row.group_id for row in validation.records}:
        raise ValueError("train_validation_groups_overlap")
    if type(vocab_limit) is not int or not 32 <= vocab_limit <= 8_192:
        raise ValueError("b3_vocab_limit")
    if type(seq_limit) is not int or not 8 <= seq_limit <= 128:
        raise ValueError("b3_seq_limit")
    counts = Counter(word for row in allowed for word, _, _ in _tokens(row.text))
    vocab = {word: index for index, word in enumerate(sorted(counts, key=lambda word: (-counts[word], word))[:vocab_limit - 3], 3)}
    intents = {name: index for index, name in enumerate(sorted({row.intent for row in labeled}))}
    slot_types = sorted({span[0] for row in labeled for span in row.slots})
    bio = {"O": 0} | {f"{prefix}-{slot}": index
                      for index, (slot, prefix) in enumerate(((slot, tag) for slot in slot_types for tag in ("B", "I")), 1)}
    if len(intents) < 2 or not vocab:
        raise ValueError("b3_insufficient_labels")
    return NeuralInput(MappingProxyType(vocab), MappingProxyType(intents), MappingProxyType(bio), seq_limit)


def build_encoder(spec: NeuralInput, *, seed: int = 41, device: str = "cpu", token_head: bool = False):
    """Create a fresh compact encoder. No network, pretrained weights or action outputs."""
    if device not in {"cpu", "cuda"} or type(token_head) is not bool or type(seed) is not int:
        raise ValueError("b3_invalid_encoder_config")
    try:
        import torch
        from torch import nn
    except ImportError as error:
        raise ValueError("b3_torch_unavailable") from error
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("b3_cuda_unavailable")
    torch.manual_seed(seed)

    class Encoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.embeddings = nn.Embedding(len(spec.vocabulary) + 3, 64, padding_idx=PAD)
            self.recurrent = nn.GRU(64, 64, batch_first=True, bidirectional=True)
            self.intent = nn.Linear(128, len(spec.intent_ids))
            self.slots = nn.Linear(128, len(spec.bio)) if len(spec.bio) > 1 else None
            self.masked_tokens = nn.Linear(128, len(spec.vocabulary) + 3) if token_head else None

        def forward(self, ids):
            mask = ids.ne(PAD)
            lengths = mask.sum(dim=1)
            packed = nn.utils.rnn.pack_padded_sequence(self.embeddings(ids), lengths.detach().cpu(),
                                                       batch_first=True, enforce_sorted=False)
            packed_states, _ = self.recurrent(packed)
            states, _ = nn.utils.rnn.pad_packed_sequence(packed_states, batch_first=True, total_length=ids.shape[1])
            pooled = (states * mask.unsqueeze(-1)).sum(dim=1) / lengths.unsqueeze(-1)
            return {
                "intent": self.intent(pooled),
                "slots": self.slots(states) if self.slots is not None else None,
                "masked_tokens": self.masked_tokens(states) if self.masked_tokens is not None else None,
                "vector": nn.functional.normalize(pooled, p=2, dim=-1),
            }

    return Encoder().to(device)
