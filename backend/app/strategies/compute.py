"""CLI for deterministic Minervini and Weinstein strategy evaluation."""
from __future__ import annotations

import argparse
import logging
from datetime import date

from app.data.bhavcopy import make_engine
from app.strategies.engine import STRATEGIES, compute_strategies


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate deterministic strategies from SQL indicators and daily OHLCV"
    )
    parser.add_argument("--start", type=date.fromisoformat,
                        help="First signal date YYYY-MM-DD; earlier snapshots are used for warm-up")
    parser.add_argument("--end", type=date.fromisoformat, default=date.today(),
                        help="Last signal date YYYY-MM-DD")
    parser.add_argument("--series", default="EQ", help="NSE security series (default EQ)")
    parser.add_argument("--strategies", default="MINERVINI,WEINSTEIN,TRADERLION_RS,VCP",
                        help="Comma-separated strategy names: " + ",".join(STRATEGIES))
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S", force=True)
    selected = [item.strip().upper() for item in args.strategies.split(",") if item.strip()]
    result = compute_strategies(
        make_engine(), start=args.start, end=args.end, series=args.series,
        strategies=selected, batch_size=args.batch_size,
    )
    print(result)


if __name__ == "__main__":
    main()
