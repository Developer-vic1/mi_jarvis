import json

import pytest

from ml.experiments.f2.artifacts import pack_linear, unpack_linear
from ml.experiments.f2.baselines import fit_linear, fit_vectors
from ml.experiments.f2.contracts import OOS
from ml.experiments.f2.corpus import ApprovedSplit, DatasetRow
from ml.experiments.f2.evaluation import measure, require_experiment_coverage, retrieval_metrics
from ml.experiments.f2.neural import UNK, prepare_neural_input
from ml.experiments.f2.rules import baseline
from ml.experiments.f2.taxonomy import DRAFT_MAPPING, draft_mappings, mappings


def fake_rows(split, contexts):
    labels = {
        "apps.open": ["abre editor azul", "inicia el cuaderno naranja", "lanza el editor externo"],
        "git.log": ["muestra el historial del repositorio", "lista commits antiguos", "consulta historial git"],
        OOS: ["cocina la cena con verduras", "tolera el sabor del limón", "dame una receta de guiso"],
    }
    values = tuple(
        DatasetRow(f"{split}-{i}-{j}", f"{split}-group-{i}-{j}", f"{utterance} {context}", intent,
                   "positive", "request", "propose" if intent != OOS else "abstain", (), "labeled", None)
        for i, (intent, examples) in enumerate(labels.items())
        for j, (utterance, context) in enumerate(zip(examples, contexts))
    )
    return ApprovedSplit(split, values, "a" * 64, ("b" * 64,))


def test_f2_07_mapping_is_complete_but_pending():
    draft = draft_mappings()
    assert len(draft) == 60
    assert draft["audio_volume_other"]["target_intent"] == "audio.set_volume"
    assert draft["audio_volume_down"]["disposition"] == "reject"
    assert draft["iot_hue_lightoff"]["target_intent"] is None
    with pytest.raises(ValueError, match="unapproved_massive_mapping"):
        mappings(json.loads(DRAFT_MAPPING.read_text(encoding="utf-8")), for_training=True)


def test_f2_11_f2_12_f2_14_numerical_smoke_ephemeral():
    training = fake_rows("train", ["alfa", "betas", "gamma"])
    validation = fake_rows("validation", ["valúnico", "valcaso", "valmuestra"])
    checkpoint = fit_linear(training, validation)
    words = checkpoint.features.transformer_list[0][1].vocabulary_
    assert "valúnico" not in words
    prediction = checkpoint.predict("abre editor azul")
    prediction.check("abre editor azul")
    assert len(prediction.top_k) == 3
    b0 = measure(validation.records, baseline, {"apps.open", "git.log"})
    b1 = measure(validation.records, checkpoint.predict, {"apps.open", "git.log"})
    assert b0["calibration"] is None
    assert b1["rows"] == 9 and b1["calibration"]["count"] == 9
    raw, expected = pack_linear(checkpoint)
    recalled = unpack_linear(raw, expected).predict("abre editor azul")
    assert prediction == recalled
    with pytest.raises(ValueError, match="checkpoint_integrity"):
        unpack_linear(raw + b" ", expected)


def test_f2_17_f2_18_normalization_and_frozen_relevance():
    import numpy as np

    vectors = fit_vectors(fake_rows("train", ["alfa", "beta", "gamma"]), dimensions=4)
    out = vectors.dense(["abre el editor azul", "consulta historial git"])
    assert out.shape == (2, 4) and np.isfinite(out).all()
    assert np.allclose(np.linalg.norm(out, axis=1), 1.)
    scores = retrieval_metrics([["irrelevante", "b"], []], [{"b"}, set()])
    assert scores == {"recall_at_5": 1.0, "mrr": .5, "judged_queries": 1, "no_result_queries": 1,
                      "no_result_false_response_rate": 0.0}


def test_f2_10_f2_19_b3_vocabulary_is_train_only_and_tiny_holdout_cannot_pass():
    from dataclasses import replace

    train = fake_rows("train", ["alfa", "beta", "gamma"])
    validation = fake_rows("validation", ["valúnico", "valcaso", "válido"])
    annotated = replace(train.records[0], text="abre lápiz azul",
                        slots=(("app_id", 5, 15, "text", "lápiz azul"),))
    net = prepare_neural_input(replace(train, records=(annotated, *train.records[1:])), validation)
    assert "valúnico" not in net.vocabulary
    result = net.encode(annotated)
    assert result.spans == ((0, 4), (5, 10), (11, 15))
    assert result.tags == (0, net.bio["B-app_id"], net.bio["I-app_id"])
    assert net.encode(validation.records[0]).ids[-1] == UNK
    with pytest.raises(ValueError, match="b3_slot_not_aligned_or_truncated"):
        net.encode(replace(annotated, slots=(("app_id", 6, 15, "text", "ápiz azul"),)))
    with pytest.raises(ValueError, match="insufficient_independent_evaluation_groups"):
        require_experiment_coverage(validation, fake_rows("test", ["tuno", "tdos", "ttres"]), {"apps.open", "git.log"})
