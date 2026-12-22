"""Check DocVault against the design's success criteria.

Search accuracy (target: the right document ranks first for at least 8 of 10 queries):
    DATABASE_URL=... python scripts/check_success.py search cases.json
  cases.json is a list of real test-user queries with the document they meant:
    [{"user_id": 1, "query": "electricity bill", "expected_doc_id": 42}, ...]
  This checks database search only; the chat agent can also retry with synonyms.

Reply time (target: p50 under 5 s, p95 under 10 s), from the app's JSON logs:
    python scripts/check_success.py latency app-logs.jsonl
  Uses the `chat_message_handled` events; file saves are reported separately from text replies.
"""
import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))]


async def check_search(cases_path: str) -> bool:
    import asyncpg

    from app import database
    from app.core.config import settings
    from app.services import docs

    cases = json.loads(Path(cases_path).read_text(encoding="utf-8"))
    if not cases:
        print("No cases to check.")
        return False
    # read-only: no migrations, unlike database.init_pool()
    database._pool = await asyncpg.create_pool(settings.database_url, **database._pool_kwargs(settings.database_url))
    hits, timings = 0, []
    try:
        for case in cases:
            started = time.monotonic()
            found = await docs.search_docs(case["user_id"], case["query"])
            timings.append((time.monotonic() - started) * 1000)
            first = found[0].id if found else None
            ok = first == case["expected_doc_id"]
            hits += ok
            print(f"{'PASS' if ok else 'MISS'}  {case['query']!r}: expected {case['expected_doc_id']}, got {first}")
    finally:
        await database._pool.close()
    rate = hits / len(cases)
    print(f"\nRight document first: {hits}/{len(cases)} ({rate:.0%}); target 80%")
    print(f"Search time: p50 {_percentile(timings, 50):.0f} ms, p95 {_percentile(timings, 95):.0f} ms")
    return rate >= 0.8


def check_latency(log_path: str) -> bool:
    durations: dict[str, list[float]] = {"text": [], "file": []}
    with open(log_path, encoding="utf-8") as f:
        for line in f:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("event") == "chat_message_handled" and record.get("outcome") in durations:
                durations[record["outcome"]].append(record["duration_ms"] / 1000)
    ok = True
    for kind, values in durations.items():
        if not values:
            print(f"{kind}: no messages in the log")
            continue
        p50, p95 = statistics.median(values), _percentile(values, 95)
        line = f"{kind}: {len(values)} messages, p50 {p50:.1f} s, p95 {p95:.1f} s"
        if kind == "text":
            ok = p50 < 5 and p95 < 10
            line += f" (target p50 < 5 s, p95 < 10 s: {'met' if ok else 'NOT met'})"
        print(line)
    return ok and bool(durations["text"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="check", required=True)
    sub.add_parser("search").add_argument("cases")
    sub.add_parser("latency").add_argument("logs")
    args = parser.parse_args()
    ok = asyncio.run(check_search(args.cases)) if args.check == "search" else check_latency(args.logs)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
