"""Supervised B1 and unsupervised B2 fit stages. Nothing runs on import."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .contracts import Candidate, OOS
from .corpus import ApprovedSplit
from .rules import extract_slots, input_guards


def _training(split: ApprovedSplit, roles: set):
    if type(split) is not ApprovedSplit or split.name != "train" or not split.source_manifests:
        raise ValueError("requires_approved_training_split")
    subset = [row for row in split.records if row.role in roles]
    if len(subset) < 2:
        raise ValueError("not_enough_training_rows")
    return subset


def _labels(split: ApprovedSplit):
    return [row for row in split.records if row.role == "labeled"]


def _vectorizers():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.pipeline import FeatureUnion

    return FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), max_features=12_000, sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char", ngram_range=(3, 5), max_features=24_000, sublinear_tf=True)),
    ])


def _calibrated_probability(probabilities, temperature):
    import numpy as np
    from scipy.special import softmax

    return softmax(np.log(np.maximum(probabilities, 1e-12)) / temperature, axis=1)


@dataclass
class LinearModel:
    features: object
    classifier: object
    temperature: float
    threshold: float
    margin: float
    support: frozenset

    def predict(self, text: str) -> Candidate:
        matrix = self.features.transform([text])
        values = _calibrated_probability(self.classifier.predict_proba(matrix), self.temperature)[0]
        ranks = tuple(sorted(zip(self.classifier.classes_, map(float, values)), key=lambda item: (-item[1], item[0])))
        ranks = tuple((str(label), score) for label, score in ranks[:5])
        intent, score = ranks[0]
        if matrix.nnz == 0 or intent not in self.support or intent == OOS:
            reason = "out_of_scope"
        elif score < self.threshold or score - ranks[1][1] < self.margin:
            reason = "uncertain_prediction"
        else:
            reason = None
        selected = None if reason else intent
        polarity, mode, _ = input_guards(text)
        return Candidate("b1-tfidf", "1", "tfidf-word12-char35-v1", None, ranks, selected,
                         extract_slots(text, selected), polarity, mode, "calibrated",
                         calibration_version="val-temperature-v1", abstention_reason=reason)


def _select_gate(labels, classes, values, train_support):
    """Choose score and margin from validation only."""
    import numpy as np

    ranks = np.argsort(-values, axis=1, kind="stable")
    best = np.asarray(classes)[ranks[:, 0]]
    highest = values[np.arange(len(values)), ranks[:, 0]]
    margin = highest - values[np.arange(len(values)), ranks[:, 1]]
    in_scope = np.asarray(labels) != OOS
    if not in_scope.any() or in_scope.all():
        raise ValueError("validation_needs_in_scope_and_oos")
    supported = np.isin(best, list(train_support - {OOS}))
    candidates = []
    for threshold in np.arange(.35, .91, .05):
        for gap in (0.05, 0.10, 0.15, 0.20):
            accepts = (highest >= threshold) & (margin >= gap) & supported
            oos = float((~accepts[~in_scope]).mean())
            valid = float(accepts[in_scope].mean())
            candidates.append((oos >= .90 and valid >= .90, (oos + valid) / 2, oos, valid, threshold, gap))
    *_, threshold, gap = max(candidates)
    return float(threshold), gap


def fit_linear(train: ApprovedSplit, validation: ApprovedSplit, *, seed: int = 41) -> LinearModel:
    training = _training(train, {"labeled"})
    if type(validation) is not ApprovedSplit or validation.name != "validation" or not validation.source_manifests:
        raise ValueError("requires_approved_validation_split")
    if {row.group_id for row in training} & {row.group_id for row in validation.records}:
        raise ValueError("train_validation_groups_overlap")
    groups = defaultdict(set)
    for row in training:
        groups[row.intent].add(row.group_id)
    support = frozenset(label for label, owners in groups.items() if len(owners) >= 2)
    if OOS not in groups or len(support - {OOS}) < 2:
        raise ValueError("training_needs_local_classes_and_oos")
    valid = _labels(validation)
    if not valid or set(row.intent for row in valid) != set(groups):
        raise ValueError("validation_coverage")

    import numpy as np
    from scipy.optimize import minimize_scalar
    from sklearn.linear_model import LogisticRegression

    features = _vectorizers()
    design = features.fit_transform([row.text for row in training])
    model = LogisticRegression(class_weight="balanced", max_iter=300, random_state=seed)
    model.fit(design, [row.intent for row in training])
    labels = [row.intent for row in valid]
    actual = np.searchsorted(model.classes_, labels)
    val_design = features.transform([row.text for row in valid])
    raw = model.predict_proba(val_design)

    def nll(temperature):
        output = _calibrated_probability(raw, temperature)
        return -float(np.log(output[np.arange(len(actual)), actual]).mean())

    calibration = minimize_scalar(nll, method="bounded", bounds=(0.1, 10))
    if not calibration.success or not np.isfinite(calibration.x):
        raise ValueError("calibration_failed")
    values = _calibrated_probability(raw, calibration.x)
    # An empty feature vector must abstain in calibration just as in inference.
    values[np.asarray(val_design.getnnz(axis=1) == 0).ravel()] = 0
    threshold, margin = _select_gate(labels, model.classes_, values, support)
    return LinearModel(features, model, float(calibration.x), threshold, margin, support)


@dataclass
class VectorModel:
    features: object
    svd: object
    clusters: object

    def dense(self, texts):
        from sklearn.preprocessing import normalize

        return normalize(self.svd.transform(self.features.transform(texts)))

    def sparse(self, texts):
        from sklearn.preprocessing import normalize

        return normalize(self.features.transform(texts))


def fit_vectors(train: ApprovedSplit, *, dimensions: int = 64, seed: int = 41) -> VectorModel:
    rows = _training(train, {"labeled", "unlabeled"})
    if type(dimensions) is not int or not 2 <= dimensions <= 128:
        raise ValueError("invalid_svd_dimensions")
    from sklearn.cluster import KMeans
    from sklearn.decomposition import TruncatedSVD
    from sklearn.preprocessing import normalize

    features = _vectorizers()
    matrix = features.fit_transform([row.text for row in rows])
    width = min(dimensions, matrix.shape[0] - 1, matrix.shape[1] - 1)
    if width < 2:
        raise ValueError("insufficient_svd_rank")
    svd = TruncatedSVD(n_components=width, random_state=seed)
    dense = normalize(svd.fit_transform(matrix))
    clusters = KMeans(n_clusters=min(8, len(rows) // 2), random_state=seed, n_init=10)
    clusters.fit(dense)
    return VectorModel(features, svd, clusters)
