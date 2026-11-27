import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from openpyxl import Workbook

from agent.agent_studio.scenario_data import contract, inspect_table, load_training
from agent.agent_studio.scenario_model import predict, train


def schema_for(names, **changes):
    return dict(dict(features=[dict(name=name, type="number") for name in names],
                     target_column="实际", target_unit="kWh", frequency="day", order_mode="file_order",
                     time_column="", timezone="Asia/Shanghai", lead_steps=1, label_delay_steps=0), **changes)


def test_50_indicators_preserve_holdout_and_reload():
    x = np.random.default_rng(20261120).normal(size=(1826, 50))
    y = 50000 + 1200*x[:, 0] - 500*x[:, 1] + 300*x[:, 2]**2
    names = [f"指标{i}" for i in range(50)]
    schema = schema_for(names)
    model, report = train(x, y, list(range(1826)), schema)
    assert report["algorithm"] == "ridge_quadratic"
    assert report["mae"] < 2
    features = dict(reversed(list(zip(names, [1, -1, 2] + [0] * 47))))
    value, _ = predict(json.loads(json.dumps(model, allow_nan=False)), schema, features)
    assert abs(value - 52900) < 3
    assert value == predict(model, schema, features)[0]
    y[1460:] += 800
    _, shifted = train(x, y, list(range(1826)), schema)
    assert shifted["validation_mae"] == report["validation_mae"]
    renamed = [f"参数{i}" for i in range(50)]
    _, linear = train(x, 1000 + 321*x[:, 1] - 175*x[:, 3], list(range(1826)), schema_for(renamed))
    assert linear["algorithm"] == "ridge_linear"


def test_csv_and_excel_match_and_keep_zero():
    records = [["日期", "实际", "温度", "班次"], ["2025-01-02", 20, 3, 1], ["2025-01-01", 0, 1, 0]]
    with TemporaryDirectory() as directory:
        csv = Path(directory) / "source.csv"
        csv.write_text("\n".join(",".join(map(str, row)) for row in records))
        xlsx = Path(directory) / "source.xlsx"
        wb = Workbook()
        for record in records:
            wb.active.append(record)
        wb.save(xlsx)
        datasets = []
        for path in (csv, xlsx):
            info = inspect_table(path, path.suffix)
            schema = contract(schema_for(["温度", "班次"], order_mode="target_time", time_column="日期"), info["headers"])
            datasets.append(load_training(path, path.suffix, schema, info["row_count"]))
        for a, b in zip(*datasets):
            assert np.array_equal(a, b)
        assert datasets[0][1].tolist() == [0, 20]


def test_bounded_qr_matches_direct_ridge():
    from unittest.mock import patch
    from agent.agent_studio import scenario_model

    x = np.random.default_rng(13).normal(size=(100, 3))
    y = 20 + x[:, 0] * 30 + 10 * x[:, 1]**2
    keys = ["甲", "乙", "丙"]
    schema = schema_for(keys)
    ideal, ideal_report = train(x, y, list(range(len(x))), schema)
    with patch.object(scenario_model, "FIT_BLOCK_ROWS", 11):
        bounded, bounded_report = train(x, y, list(range(len(x))), schema)
        assert bounded_report["algorithm"] == ideal_report["algorithm"]
        assert abs(bounded_report["mae"] - ideal_report["mae"]) < 1e-8
        example = dict(zip(keys, x[70].tolist()))
        assert abs(predict(ideal, schema, example)[0] - predict(bounded, schema, example)[0]) < 1e-8
