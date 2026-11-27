"""Replay a labeled JSON corpus using Chat's authorized RAG and NL2SQL composition."""
import argparse
import asyncio
import json
import math
import time
from pathlib import Path


def contains_all(texts, snippets):
    return all(any(snippet in text for text in texts) for snippet in snippets)


class ObservedModel:
    def __init__(self, model):
        self.model = model
        self.documents = []

    async def achat(self, messages, **options):
        self.documents = list(json.loads(messages[-1]['content'])['资料'].values())
        return await self.model.achat(messages, **options)


async def benchmark(cases, username):
    from models.chat.knowledge_composition import combine_knowledge
    from client.llm_client import get_llm_client
    from models.chat.router import retrieve_authorized_documents

    model = await asyncio.to_thread(get_llm_client)
    for top_k in (20, 35, 50):
        times, retrieval, answers = [], [], []
        failures = 0
        for case in cases:
            target = {tuple(pair) for pair in case['sources']}
            evidence = case['evidence']
            recalled, stats, excerpts = set(), {}, {}
            start = time.perf_counter()
            hits = await asyncio.to_thread(
                retrieve_authorized_documents, username, case['question'], case['collections'], top_k,
                stats, True, 8, plan_comparisons=True, precise_queries=True, observe_recall=recalled.update,
            )
            observed = ObservedModel(model)
            answer, used = ('', [])
            if hits:
                answer, used = await combine_knowledge(observed, case['question'], '', hits, excerpts=excerpts,
                                                       stats=stats, privacy_enabled=True)
            times.append((time.perf_counter() - start) * 1000)
            if stats.get('status') in ('failed', 'partial') or stats.get('composition_status') == 'failed':
                failures += 1
            if target:
                selected_keys = {(hit['collection'], hit['id']) for hit in hits}
                cited_keys = {(hits[index]['collection'], hits[index]['id']) for index in used}
                retrieval.append((len(target & recalled) / len(target), len(target & selected_keys) / len(target),
                                  contains_all(observed.documents, evidence),
                                  target <= cited_keys and contains_all(excerpts.values(), evidence)))
            conclusion = answer.partition('**结论** ')[2] or answer
            refused = not conclusion or '暂无法确认' in conclusion
            required = case['required']
            matches = contains_all([conclusion], required) if required else refused
            matches = matches and not any(term in conclusion for term in case.get('forbidden', []))
            answers.append((matches, refused, bool(required)))
        ordered = sorted(times)
        metrics = {'top_k': top_k, 'cases': len(cases), 'positive_sources': len(retrieval),
                   'p95_ms': round(ordered[math.ceil(.95 * len(times)) - 1]), 'degraded_or_failed': failures,
                   'conclusion_match': round(sum(match for match, _, _ in answers) / len(answers), 4)}
        for index, label in enumerate(('recall', 'rerank_recall', 'input_coverage', 'citation_coverage')):
            metrics[label] = round(sum(row[index] for row in retrieval) / len(retrieval), 4) if retrieval else None
        no_answer = [refused for _, refused, required in answers if not required]
        metrics['refusal_rate'] = round(sum(no_answer) / len(no_answer), 4) if no_answer else None
        answerable = [refused for _, refused, required in answers if required]
        metrics['false_refusal_rate'] = round(sum(answerable) / len(answerable), 4) if answerable else None
        print(json.dumps(metrics))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', type=Path, help='Labeled JSON array from an isolated knowledge corpus')
    parser.add_argument('--username', required=True, help='Approved account in the isolated environment')
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding='utf-8'))
    if not cases:
        parser.error('cases must contain at least one labeled question')
    asyncio.run(benchmark(cases, args.username))


if __name__ == '__main__':
    main()
