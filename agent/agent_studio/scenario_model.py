"""Versioned deterministic regression with chronological validation."""
from datetime import datetime

import numpy as np

from agent.agent_studio.scenario_data import number, period

ALGORITHMS = ("median", "ridge_linear", "ridge_quadratic")
FIT_BLOCK_ROWS = 8192


def _transform(x, artifact):
    z = (x - artifact["mean"]) / artifact["scale"]
    z[:, artifact["constant_indices"]] = 0
    return np.column_stack((z, z * z)) if artifact["algorithm"] == "ridge_quadratic" else z


def _fit(x, y, algorithm):
    artifact = {"algorithm": algorithm}
    if algorithm == "median":
        return dict(artifact, intercept=float(np.median(y)))
    scale = x.std(axis=0)
    constant = scale == 0
    artifact.update(mean=x.mean(axis=0).tolist(), scale=np.where(constant, 1, scale).tolist(),
                    constant_indices=np.flatnonzero(constant).tolist())
    columns = 1 + x.shape[1] * (2 if algorithm == "ridge_quadratic" else 1)
    penalty = np.eye(columns)
    penalty[0, 0] = 0
    if not np.isfinite(scale).all() or not np.isfinite(artifact["mean"]).all():
        raise ValueError("指标数值范围过大，请统一缩放后重训")
    # QR on bounded blocks preserves the augmented least-squares objective
    # without retaining the entire quadratic design matrix.
    system = np.empty((0, columns + 1))
    for start in range(0, len(x), FIT_BLOCK_ROWS):
        block = x[start:start + FIT_BLOCK_ROWS]
        design = np.column_stack((np.ones(len(block)), _transform(block, artifact), y[start:start + len(block)]))
        if not np.isfinite(design).all():
            raise ValueError("指标数值范围过大，请统一缩放后重训")
        system = np.vstack((system, design))
        if len(x) > FIT_BLOCK_ROWS:
            system = np.linalg.qr(system, mode="r")
    weights = np.linalg.lstsq(np.vstack((system[:, :-1], penalty)),
                              np.r_[system[:, -1], np.zeros(columns)], rcond=None)[0]
    return dict(artifact, intercept=float(weights[0]), coef=weights[1:].tolist())


def _evaluate(x, artifact):
    if artifact["algorithm"] == "median":
        return np.full(len(x), artifact["intercept"])
    values = np.empty(len(x))
    for start in range(0, len(x), FIT_BLOCK_ROWS):
        block = x[start:start + FIT_BLOCK_ROWS]
        values[start:start + len(block)] = artifact["intercept"] + _transform(block, artifact) @ artifact["coef"]
    return values


def _parameter(value):
    if type(value) not in (int, float):
        raise ValueError("模型参数须为 JSON 数字")
    return number(value)


def validate_artifact(artifact, schema):
    names = [field["name"] for field in schema["features"]]
    if (not isinstance(artifact, dict) or type(artifact.get("format_version")) is not int
            or artifact["format_version"] != 1 or artifact.get("algorithm") not in ALGORITHMS):
        raise ValueError("模型格式版本或算法不受支持")
    if artifact.get("features") != names or artifact.get("unit") != schema["target_unit"]:
        raise ValueError("模型指标顺序或目标单位与 schema 不一致")
    _parameter(artifact.get("intercept"))
    algorithm = artifact["algorithm"]
    if algorithm != "median":
        size = len(names)
        for field, length in (("mean", size), ("scale", size),
                              ("coef", size * (2 if algorithm == "ridge_quadratic" else 1))):
            items = artifact.get(field)
            if not isinstance(items, list) or len(items) != length:
                raise ValueError(f"模型参数 {field} 须包含 {length} 个数字")
            for value in items:
                _parameter(value)
        if any(value <= 0 for value in artifact["scale"]):
            raise ValueError("模型参数 scale 必须为正数")
        indices = artifact.get("constant_indices")
        if not isinstance(indices, list) or any(type(i) is not int or not 0 <= i < size for i in indices):
            raise ValueError("模型参数 constant_indices 须为有效的零基指标下标列表")
    ranges = artifact.get("ranges", {})
    if not isinstance(ranges, dict) or any(
        key not in names or not isinstance(pair, list) or len(pair) != 2
        or _parameter(pair[0]) > _parameter(pair[1]) for key, pair in ranges.items()
    ):
        raise ValueError("模型指标范围须为从小到大的两个数值")


def predict(artifact, schema, features):
    names = [field["name"] for field in schema["features"]]
    if not isinstance(features, dict):
        raise ValueError("指标必须按名称提交")
    if set(features) != set(names):
        missing = "、".join(sorted(set(names) - set(features)))
        extra = "、".join(sorted(set(features) - set(names)))
        raise ValueError(f"指标不匹配。缺少 {missing or '无'}，多出 {extra or '无'}")
    values = {}
    for field in schema["features"]:
        name = field["name"]
        try:
            values[name] = number(features[name], field["type"])
        except ValueError as exc:
            raise ValueError(f"「{name}」{exc}") from None
    try:
        validate_artifact(artifact, schema)
        result = float(_evaluate(np.array([list(values.values())]), artifact)[0])
        if not np.isfinite(result):
            raise ArithmeticError
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise RuntimeError("模型参数损坏或格式不受支持") from None
    except ArithmeticError:
        raise ValueError("输入数值范围过大，无法得到有限预测") from None
    warnings = [f"「{key}」超出训练范围" for key, (low, high) in artifact.get("ranges", {}).items()
                if not low <= values[key] <= high]
    return result, warnings


def train(x, y, times, schema):
    n = len(y)
    a, b, c = (n * step // 10 for step in (6, 7, 8))
    gap = schema["lead_steps"] + schema["label_delay_steps"]
    dated = schema["order_mode"] == "target_time"
    frequency = schema["frequency"]
    periods = np.array([period(datetime.fromisoformat(t), frequency) for t in times]) if dated else np.arange(n)

    def end(start):
        return int(np.searchsorted(periods, periods[start] - gap, side="left"))

    if not 0 < a < b < c < n or end(a) < 2:
        raise ValueError("样本不足，无法在当前提前期和实绩延迟下完成时间回测")
    scores = {}
    for algorithm in ALGORITHMS:
        error = 0.0
        for start, stop in ((a, b), (b, c)):
            bound = end(start)
            model = _fit(x[:bound], y[:bound], algorithm)
            error += float(np.abs(y[start:stop] - _evaluate(x[start:stop], model)).sum())
        scores[algorithm] = error / (c - a)
    winner = min(ALGORITHMS, key=scores.__getitem__)
    bound = end(c)
    tested = _fit(x[:bound], y[:bound], winner)
    errors = y[c:] - _evaluate(x[c:], tested)
    baseline = float(np.abs(y[c:] - np.median(y[:bound])).mean())
    report = dict(validation_mae=scores, mae=float(np.abs(errors).mean()),
                  rmse=float(np.sqrt(np.mean(errors**2))), baseline_mae=baseline,
                  better_than_baseline=float(np.abs(errors).mean()) < baseline,
                  test_rows=n-c, test_range=[times[c], times[-1]],
                  evaluation_train_rows=bound, evaluation_train_range=[times[0], times[bound-1]],
                  final_train_rows=n, final_train_range=[times[0], times[-1]],
                  algorithm=winner, unit=schema["target_unit"])
    weekly = {"15min": 672, "hour": 168, "day": 7}.get(frequency)
    weekly_errors = []
    if dated and weekly and weekly > gap:
        by_period = dict(zip(periods, y))
        weekly_errors = [abs(y[i] - by_period[periods[i] - weekly]) for i in range(c, n)
                         if periods[i] - weekly in by_period]
    report["weekly_baseline"] = dict(rows=len(weekly_errors),
                                     mae=float(np.mean(weekly_errors)) if weekly_errors else None)
    artifact = _fit(x, y, winner)
    names = [field["name"] for field in schema["features"]]
    quantiles = np.percentile(x, [0, 25, 50, 75, 100], axis=0)
    artifact.update(format_version=1, features=names, unit=schema["target_unit"],
                    ranges=dict(zip(names, quantiles[[0, 4]].T.tolist())),
                    quantiles=dict(zip(names, quantiles[1:4].T.tolist())))
    effects = []
    for i, name in enumerate(names):
        variants = np.tile(quantiles[2], (2, 1))
        variants[:, i] = quantiles[[1, 3], i]
        delta = float(np.diff(_evaluate(variants, artifact))[0])
        effects.append(dict(name=name, low=float(variants[0, i]), high=float(variants[1, i]),
                            change=delta, constant=bool(quantiles[0, i] == quantiles[4, i])))
    report["effects"] = sorted(effects, key=lambda item: -abs(item["change"]))
    report["small_sample"] = n < max(30, 2 * len(names))
    return artifact, report
