from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from psycopg.types.json import Jsonb

from .db import apply_sql_file, connection
from .services.a_share_master import sync_a_share_master
from .services.candidate_pipeline import generate_candidates
from .services.deepseek_client import validate_configured_models
from .services.event_aggregator import cluster_all_pending_documents, cluster_pending_documents
from .services.feed_collector import collect_all_sources, filter_existing_pending_information
from .services.global_market_collector import collect_global_market
from .services.impact_pipeline import analyze_all_pending, analyze_pending
from .services.retention import cleanup_expired_information
from .services.simulation_pipeline import open_latest_cohort, update_simulation


ROOT = Path(__file__).resolve().parents[1]


def migrate() -> None:
    for path in sorted((ROOT / "sql").glob("*.sql")):
        apply_sql_file(path)
        print(f"applied {path.name}")


def collect_information() -> dict[str, Any]:
    collection = collect_all_sources()
    clustering = cluster_pending_documents()
    return {"collection": collection, "clustered_documents": clustering}


def collect_incremental_cycle() -> dict[str, Any]:
    collection = collect_all_sources(force=True)
    market = collect_global_market()
    retention = cleanup_expired_information(days=7)
    clustering = cluster_all_pending_documents()
    return {
        "collection": collection,
        "global_market": market,
        "retention": retention,
        "clustering": clustering,
    }


def run_information_cycle() -> dict[str, Any]:
    cycle = collect_incremental_cycle()
    analysis = analyze_all_pending()
    return {
        **cycle,
        "analysis": analysis,
    }


def cluster_global() -> list[dict[str, Any]]:
    return cluster_pending_documents()


def analyze_global() -> list[dict[str, Any]]:
    return analyze_pending()


def analyze_all_global() -> dict[str, Any]:
    return analyze_all_pending()


def check_deepseek() -> dict[str, Any]:
    return validate_configured_models()


def collect_market() -> list[dict[str, Any]]:
    return collect_global_market()


def cleanup_information() -> dict[str, Any]:
    return cleanup_expired_information(days=7)


def filter_pending_information() -> dict[str, int]:
    return filter_existing_pending_information()


def sync_security_master() -> dict[str, int]:
    return sync_a_share_master()


def generate_daily_candidates() -> dict[str, Any]:
    return asyncio.run(generate_candidates())


def open_daily_simulation() -> dict[str, Any]:
    return open_latest_cohort()


def update_daily_simulation() -> dict[str, Any]:
    return asyncio.run(update_simulation())


def result_size(result: Any) -> int:
    if isinstance(result, list):
        return len(result)
    if isinstance(result, dict):
        list_total = sum(len(value) for value in result.values() if isinstance(value, list))
        numeric_values = [
            int(value)
            for value in result.values()
            if isinstance(value, int) and not isinstance(value, bool)
        ]
        return list_total or max(numeric_values, default=0)
    return 0


def run_tracked(job_name: str, function: Callable[[], Any]) -> Any:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO job_runs (job_name) VALUES (%s) RETURNING id",
            (job_name,),
        )
        job_id = cursor.fetchone()["id"]
        conn.commit()

    try:
        result = function()
    except Exception as exc:
        with connection() as conn, conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE job_runs
                SET finished_at = NOW(), status = 'error', error_summary = %s
                WHERE id = %s
                """,
                (str(exc)[:500], job_id),
            )
            conn.commit()
        raise

    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE job_runs
            SET finished_at = NOW(), status = 'completed', rows_processed = %s, metrics = %s
            WHERE id = %s
            """,
            (result_size(result), Jsonb({"result_size": result_size(result)}), job_id),
        )
        conn.commit()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="A-share platform background tasks")
    parser.add_argument(
        "task",
        choices=[
            "migrate",
            "collect-global",
            "collect-information",
            "collect-incremental-cycle",
            "run-information-cycle",
            "cluster-global",
            "analyze-global",
            "analyze-all-global",
            "check-deepseek",
            "collect-global-market",
            "cleanup-information",
            "filter-pending-information",
            "sync-a-share-master",
            "generate-candidates",
            "open-simulation",
            "update-simulation",
        ],
    )
    args = parser.parse_args()

    print(f"started={datetime.now(timezone.utc).isoformat()} task={args.task}")
    if args.task == "migrate":
        migrate()
    elif args.task == "collect-global":
        result = run_tracked(args.task, collect_information)
    elif args.task == "collect-information":
        result = run_tracked(args.task, collect_information)
    elif args.task == "collect-incremental-cycle":
        result = run_tracked(args.task, collect_incremental_cycle)
    elif args.task == "run-information-cycle":
        result = run_tracked(args.task, run_information_cycle)
    elif args.task == "cluster-global":
        result = run_tracked(args.task, cluster_global)
    elif args.task == "analyze-global":
        result = run_tracked(args.task, analyze_global)
    elif args.task == "analyze-all-global":
        result = run_tracked(args.task, analyze_all_global)
    elif args.task == "check-deepseek":
        result = run_tracked(args.task, check_deepseek)
    elif args.task == "collect-global-market":
        result = run_tracked(args.task, collect_market)
    elif args.task == "cleanup-information":
        result = run_tracked(args.task, cleanup_information)
    elif args.task == "filter-pending-information":
        result = run_tracked(args.task, filter_pending_information)
    elif args.task == "sync-a-share-master":
        result = run_tracked(args.task, sync_security_master)
    elif args.task == "generate-candidates":
        result = run_tracked(args.task, generate_daily_candidates)
    elif args.task == "open-simulation":
        result = run_tracked(args.task, open_daily_simulation)
    elif args.task == "update-simulation":
        result = run_tracked(args.task, update_daily_simulation)
    if args.task != "migrate":
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
