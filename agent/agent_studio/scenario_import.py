"""Read the JSON result produced by external scenario training."""
import json

from agent.agent_studio.scenario_data import MAX_ROWS, ScenarioLimit, contract, number, unique_fields
from agent.agent_studio.scenario_model import validate_artifact

RESULT_MAX_BYTES = 1024**2
PARAMETERS = {"format_version", "algorithm", "features", "unit", "intercept",
              "mean", "scale", "constant_indices", "coef", "ranges"}


def read_result(stream):
    content = stream.read(RESULT_MAX_BYTES + 1)
    if len(content) > RESULT_MAX_BYTES:
        raise ScenarioLimit("训练结果文件最多 1 MiB")
    try:
        result = json.loads(content.decode("utf-8-sig"), object_pairs_hook=unique_fields, parse_constant=number)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError("请选择有效的 UTF-8 JSON 训练结果文件") from None
    if (not isinstance(result, dict) or not {"schema", "artifact"} <= result.keys()
            or result.keys() - {"schema", "artifact", "backtest"}):
        raise ValueError("结果文件须包含 schema 和 artifact，可附带 backtest")
    schema = contract(result["schema"])
    artifact = result["artifact"]
    if not isinstance(artifact, dict) or artifact.keys() - PARAMETERS:
        raise ValueError("artifact 含有不支持的模型参数")
    validate_artifact(artifact, schema)
    backtest = result.get("backtest")
    if "backtest" in result:
        if (not isinstance(backtest, dict) or set(backtest) != {"test_rows", "mae", "rmse"}
                or type(backtest["test_rows"]) is not int or not 1 <= backtest["test_rows"] <= MAX_ROWS
                or any(type(backtest[key]) not in (int, float) or number(backtest[key]) < 0
                       for key in ("mae", "rmse"))):
            raise ValueError("backtest 须包含有效的 test_rows、mae 和 rmse")
    return schema, artifact, backtest
