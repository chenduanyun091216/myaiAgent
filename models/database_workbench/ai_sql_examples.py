"""Read operator-reviewed Vanna-style question/SQL examples; never auto-train drafts."""
import json
from difflib import SequenceMatcher
from pathlib import Path

from models.database_workbench.ai_sql_index import AiSqlSchemaIndex


def load_examples(path, database, question):
    if not path:
        return []
    try:
        with Path(path).expanduser().open('rb') as source:
            raw = source.read(524289)
        if len(raw) > 524288:
            raise ValueError
        examples = json.loads(raw)
        if not isinstance(examples, list) or len(examples) > 64:
            raise ValueError
        identity = AiSqlSchemaIndex._connection_identity(database)
        ranked = []
        for example in examples:
            if not isinstance(example, dict):
                raise ValueError
            if example.get('database') != database or example.get('connection_id') != identity:
                continue
            text, sql = example.get('question'), example.get('sql')
            if not isinstance(text, str) or not 1 <= len(text) <= 2000 or not isinstance(sql, str) or not 1 <= len(sql) <= 8000:
                raise ValueError
            score = SequenceMatcher(None, question, text).ratio()
            if score >= .45:
                ranked.append((score, example))
        return [example for _score, example in sorted(ranked, key=lambda item: item[0], reverse=True)[:3]]
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError('AI SQL 示例配置无效，请检查已审核的 JSON 示例文件') from exc
