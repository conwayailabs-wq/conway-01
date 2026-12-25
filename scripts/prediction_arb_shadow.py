#!/usr/bin/env python3
"""
scripts/prediction_arb_shadow.py
================================
Lightweight read-only Shadow Arbitrage monitor for Polymarket binary CTF books.

Runs with minimal RAM (~50 MB) and zero private keys:
  python scripts/prediction_arb_shadow.py --once --tag crypto --shares 10
  python scripts/prediction_arb_shadow.py --watch --interval 20
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skills.finance.prediction_arb_scanner import (  # noqa: E402
    scan_polymarket_ctf_shadow,
    simulate_maker_parity_from_logs,
)

_MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB cap to protect host disk


def _append_jsonl_bounded(path: Path, record: Dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > _MAX_LOG_BYTES:
        rotated = path.with_suffix(".prev.jsonl")
        if rotated.is_file():
            rotated.unlink()
        path.replace(rotated)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _format_quiet_line(compact: Dict[str, object]) -> str:
    ts = time.strftime("%H:%M:%S")
    candidates = compact.get("top_candidates") or []
    best_taker_str = "n/a"
    best_maker_str = "n/a"
    taker_rows = [c for c in candidates if isinstance(c, dict) and c.get("net_taker_edge_per_pair") is not None]
    maker_rows = [c for c in candidates if isinstance(c, dict) and c.get("maker_edge_per_pair") is not None]
    if taker_rows:
        top_t = max(taker_rows, key=lambda c: float(c["net_taker_edge_per_pair"]))
        best_taker_str = f"{float(top_t['net_taker_edge_per_pair']):+.4f} ({str(top_t.get('slug', ''))[:28]})"
    if maker_rows:
        top_m = max(maker_rows, key=lambda c: float(c["maker_edge_per_pair"]))
        best_maker_str = f"{float(top_m['maker_edge_per_pair']):+.4f} ({str(top_m.get('slug', ''))[:28]})"
    return (
        f"[{ts}] tag={compact['tag_slug']} scanned={compact['markets_scanned']} errs={compact['fetch_errors']} "
        f"taker_net={compact['net_profitable_taker']} gross={compact['gross_opportunities']} "
        f"maker_opps={compact['maker_opportunities']} best_maker={best_maker_str} best_taker={best_taker_str}"
    )


def _parse_tags(raw_tag: str) -> list[str]:
    parts = [part.strip().lower() for part in str(raw_tag or "").split(",") if part.strip()]
    if not parts:
        return [""]
    unique: list[str] = []
    for tag in parts:
        if tag not in unique:
            unique.append(tag)
        if len(unique) >= 5:
            break
    return unique


def summarize_shadow_jsonl(path: Path) -> Dict[str, object]:
    """Summarize bounded JSONL shadow logs without external dependencies."""
    paths = [p for p in (path.with_suffix(".prev.jsonl"), path) if p.is_file()]
    cycles = 0
    total_bytes = sum(p.stat().st_size for p in paths)
    by_tag: Dict[str, Dict[str, int]] = {}
    best_taker: Dict[str, object] | None = None
    best_maker: Dict[str, object] | None = None

    for p in paths:
        with p.open("r", encoding="utf-8") as fh:
            for line in fh:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                cycles += 1
                tag = str(rec.get("tag_slug") or "unknown")
                bucket = by_tag.setdefault(
                    tag,
                    {
                        "cycles": 0,
                        "markets_scanned": 0,
                        "fetch_errors": 0,
                        "gross_hits": 0,
                        "taker_net_hits": 0,
                        "maker_opp_cycles": 0,
                    },
                )
                bucket["cycles"] += 1
                bucket["markets_scanned"] += int(rec.get("markets_scanned") or 0)
                bucket["fetch_errors"] += int(rec.get("fetch_errors") or 0)
                if int(rec.get("gross_opportunities") or 0) > 0:
                    bucket["gross_hits"] += 1
                if int(rec.get("net_profitable_taker") or 0) > 0:
                    bucket["taker_net_hits"] += 1
                if int(rec.get("maker_opportunities") or 0) > 0:
                    bucket["maker_opp_cycles"] += 1

                for cand in rec.get("top_candidates") or ():
                    if not isinstance(cand, dict):
                        continue
                    t_edge = cand.get("net_taker_edge_per_pair")
                    if t_edge is not None:
                        val = float(t_edge)
                        if best_taker is None or val > float(best_taker["edge"]):
                            best_taker = {
                                "edge": round(val, 6),
                                "slug": str(cand.get("slug") or ""),
                                "tag_slug": tag,
                            }
                    m_edge = cand.get("maker_edge_per_pair")
                    if m_edge is not None:
                        val = float(m_edge)
                        if best_maker is None or val > float(best_maker["edge"]):
                            best_maker = {
                                "edge": round(val, 6),
                                "slug": str(cand.get("slug") or ""),
                                "tag_slug": tag,
                            }

    return {
        "log_path": str(path),
        "cycles": cycles,
        "file_bytes": total_bytes,
        "by_tag": by_tag,
        "best_taker_seen": best_taker,
        "best_maker_seen": best_maker,
    }


def _scan_one_tag(tag_slug: str, args: argparse.Namespace) -> None:
    report = scan_polymarket_ctf_shadow(
        tag_slug=tag_slug,
        limit=args.limit,
        shares=args.shares,
        min_net_edge_per_pair=args.min_edge,
        timeout_sec=args.timeout,
    )
    compact = {
        "mode": report["mode"],
        "tag_slug": report["tag_slug"],
        "scanned_at": report["scanned_at"],
        "markets_scanned": report["markets_scanned"],
        "fetch_errors": report["fetch_errors"],
        "gross_opportunities": report["gross_opportunities"],
        "eaten_by_taker_fees": report["eaten_by_taker_fees"],
        "net_profitable_taker": report["net_profitable_taker"],
        "maker_opportunities": report.get("maker_opportunities", 0),
        "top_candidates": report["top_candidates"],
    }
    if args.out:
        _append_jsonl_bounded(Path(args.out), compact)
    has_taker_signal = int(compact["net_profitable_taker"]) > 0 or int(compact["gross_opportunities"]) > 0
    if getattr(args, "quiet", False) and not has_taker_signal:
        print(_format_quiet_line(compact), flush=True)
    else:
        print(json.dumps(compact, indent=2, ensure_ascii=False), flush=True)


def run_once(args: argparse.Namespace) -> int:
    for tag in _parse_tags(args.tag):
        _scan_one_tag(tag, args)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Run a single shadow scan and exit.")
    parser.add_argument("--watch", action="store_true", help="Run continuous lightweight shadow scans.")
    parser.add_argument("--summary", action="store_true", help="Summarize saved JSONL shadow logs and exit.")
    parser.add_argument(
        "--maker-sim",
        action="store_true",
        help="Simulate passive Maker CTF parity fills vs. one-leg inventory risk from saved JSONL logs (paper only).",
    )
    parser.add_argument(
        "--max-pair-cost",
        type=float,
        default=0.985,
        help="Max bid_yes + bid_no entry cost for --maker-sim (default: 0.985).",
    )
    parser.add_argument("--interval", type=float, default=20.0, help="Seconds between scans in --watch mode.")
    parser.add_argument("--tag", default="crypto", help="Comma-separated Gamma API tag slugs (e.g. 15m,5m).")
    parser.add_argument("--limit", type=int, default=8, help="Max active binary markets per sweep (1..25).")
    parser.add_argument("--shares", type=float, default=10.0, help="Share quantity to walk ask depth for.")
    parser.add_argument("--min-edge", type=float, default=0.002, help="Min net taker edge per $1 pair.")
    parser.add_argument("--timeout", type=float, default=4.0, help="Per-request HTTP timeout in seconds.")
    parser.add_argument("--out", default="", help="Optional JSONL path for bounded shadow logs.")
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Print a concise one-line status per cycle unless a gross/net taker parity opportunity appears.",
    )
    args = parser.parse_args(argv)

    if args.summary or args.maker_sim:
        log_path = Path(args.out) if args.out else (ROOT / "data" / "prediction_arb_shadow.jsonl")
        if args.maker_sim:
            payload = simulate_maker_parity_from_logs(
                log_path,
                max_pair_cost=args.max_pair_cost,
                shares=args.shares,
            )
        else:
            payload = summarize_shadow_jsonl(log_path)
        print(json.dumps(payload, indent=2, ensure_ascii=False), flush=True)
        return 0

    if not args.watch:
        try:
            return run_once(args)
        except KeyboardInterrupt:
            return 0

    interval = max(5.0, float(args.interval))
    try:
        while True:
            try:
                run_once(args)
            except KeyboardInterrupt:
                return 0
            except Exception as exc:
                print(json.dumps({"error": str(exc)}), file=sys.stderr, flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

