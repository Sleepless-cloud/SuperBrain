#!/usr/bin/env python3
"""Run with .venv/bin/python scripts/evaluate.py --help; no production DB writes."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['build', 'validate', 'retrieval', 'live', 'report'])
    parser.add_argument('--dataset', type=Path, default=ROOT / 'evaluation/datasets/course_v1')
    parser.add_argument('--source-db', type=Path, default=ROOT / 'data/db.sqlite3')
    parser.add_argument('--output', type=Path, default=ROOT / 'evaluation/results/local_v1')
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--limit', type=int, default=24)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--provider')
    parser.add_argument('--judge-provider')
    parser.add_argument('--max-calls', type=int, default=300)
    parser.add_argument('--live-phase', choices=['probe', 'planning', 'generation', 'all'], default='all')
    args = parser.parse_args()
    if args.phase == 'build':
        from evaluation.dataset import build_dataset
        print(json.dumps(build_dataset(args.source_db, args.dataset), ensure_ascii=False, indent=2))
    elif args.phase == 'validate':
        from evaluation.dataset import validate_dataset
        print(json.dumps(validate_dataset(args.dataset), ensure_ascii=False, indent=2))
    elif args.phase == 'retrieval':
        from evaluation.retrieval import run_retrieval
        print(json.dumps(run_retrieval(args.dataset, args.output, args.repeats), ensure_ascii=False, indent=2))
    elif args.phase == 'live':
        from evaluation.live import run_live
        print(json.dumps(run_live(args), ensure_ascii=False, indent=2))
    else:
        from evaluation.report import generate_report
        print(generate_report(args.dataset, args.output))


if __name__ == '__main__':
    main()
