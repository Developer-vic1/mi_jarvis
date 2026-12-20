"""Non-executable JSON representation of the B1 baseline."""

from __future__ import annotations

import hashlib
import json

from .baselines import LinearModel, _vectorizers
from .contracts import OOS, TOOL_IDS, probability

_MAX_BYTES = 32 * 1024 * 1024


def pack_linear(model: LinearModel) -> tuple[bytes, str]:
    import sklearn

    stages = [
        {"name": key, "vocab": {token: int(index) for token, index in encoder.vocabulary_.items()},
         "idf": encoder.idf_.tolist()}
        for key, encoder in model.features.transformer_list
    ]
    payload = {
        "schema_version": 1, "model": "b1-tfidf", "sklearn": sklearn.__version__, "features": stages,
        "classes": model.classifier.classes_.tolist(), "coefficients": model.classifier.coef_.tolist(),
        "intercept": model.classifier.intercept_.tolist(), "support": sorted(model.support),
        "temperature": model.temperature, "threshold": model.threshold, "margin": model.margin,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > _MAX_BYTES:
        raise ValueError("checkpoint_size_limit")
    return raw, hashlib.sha256(raw).hexdigest()


def unpack_linear(raw: bytes, expected_sha256: str) -> LinearModel:
    """Accept only a locally produced checkpoint identified by a trusted receipt."""
    if not raw or len(raw) > _MAX_BYTES or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("checkpoint_integrity")
    import numpy as np
    import sklearn
    from sklearn.linear_model import LogisticRegression

    def unique_fields(pairs):
        found = dict(pairs)
        if len(pairs) != len(found):
            raise ValueError("checkpoint_duplicate_field")
        return found

    fields = {"schema_version", "model", "sklearn", "features", "classes", "coefficients",
              "intercept", "support", "temperature", "threshold", "margin"}
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if (type(data) is not dict or data.keys() != fields or type(data["schema_version"]) is not int
            or data["schema_version"] != 1 or data["sklearn"] != sklearn.__version__ or data["model"] != "b1-tfidf"):
        raise ValueError("checkpoint_incompatible")
    classes = data["classes"]
    if (type(classes) is not list or not 3 <= len(classes) <= len(TOOL_IDS) + 1
            or any(type(label) is not str or label not in TOOL_IDS | {OOS} for label in classes)
            or classes != sorted(set(classes)) or OOS not in classes):
        raise ValueError("checkpoint_classes")
    if (type(data["support"]) is not list or any(type(label) is not str or label not in classes for label in data["support"])
            or type(data["temperature"]) not in {int, float} or not .1 <= data["temperature"] <= 10
            or not probability(data["threshold"]) or not probability(data["margin"])):
        raise ValueError("checkpoint_calibration")

    features = _vectorizers()
    stored = data["features"]
    if type(stored) is not list or len(stored) != len(features.transformer_list):
        raise ValueError("checkpoint_feature_stages")
    width = 0
    for (name, vectorizer), stage in zip(features.transformer_list, stored):
        if type(stage) is not dict or stage.keys() != {"name", "vocab", "idf"} or name != stage["name"]:
            raise ValueError("checkpoint_feature_stages")
        vocabulary = stage["vocab"]
        if (type(vocabulary) is not dict or not 0 < len(vocabulary) <= vectorizer.max_features
                or any(type(i) is not int for i in vocabulary.values())
                or set(vocabulary.values()) != set(range(len(vocabulary)))):
            raise ValueError("checkpoint_vocabulary")
        idf = _array(stage["idf"], (len(vocabulary),))
        if (idf < 1).any():
            raise ValueError("checkpoint_idf")
        vectorizer.set_params(vocabulary=vocabulary)
        vectorizer.idf_ = idf
        width += len(vocabulary)

    classifier = LogisticRegression()
    classifier.classes_ = np.asarray(classes)
    classifier.coef_ = _array(data["coefficients"], (len(classes), width))
    classifier.intercept_ = _array(data["intercept"], (len(classes),))
    classifier.n_features_in_ = width
    return LinearModel(features, classifier, data["temperature"], data["threshold"], data["margin"],
                       frozenset(data["support"]))


def _array(data, shape):
    import numpy as np

    try:
        raw = np.asarray(data)
    except (ValueError, TypeError) as error:
        raise ValueError("checkpoint_numeric_shape") from error
    if raw.shape != shape or raw.dtype.kind not in "fiu":
        raise ValueError("checkpoint_numeric_shape")
    arr = raw.astype(np.float64, copy=False)
    if not np.isfinite(arr).all():
        raise ValueError("checkpoint_numeric_finite")
    return arr
