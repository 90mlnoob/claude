"""CLI to calculate and persist point-in-time technical indicator snapshots."""
from __future__ import annotations

import argparse
import logging
from datetime import date

from app.data.bhavcopy import make_engine
from app.indicators.engine import compute_and_store


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute technical indicators from SQL market data")
    parser.add_argument("--start", type=date.fromisoformat, help="First snapshot date YYYY-MM-DD; earlier SQL history is used for warm-up")
    parser.add_argument("--end", type=date.fromisoformat, default=date.today(), help="Last snapshot date YYYY-MM-DD")
    parser.add_argument("--series", default="EQ", help="NSE series; defaults to EQ")
    parser.add_argument("--benchmark", default=None, help="Index code already imported into index_ohlcv; defaults to IMI_BENCHMARK_INDEX")
    parser.add_argument("--price-basis", choices=["RAW"], default="RAW", help="Adjusted prices are disabled until corporate-action factors are validated")
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()
    if args.benchmark is None:
        from app.core.config import get_settings
        args.benchmark = get_settings().benchmark_index_code
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S", force=True)
    result = compute_and_store(
        make_engine(), start=args.start, end=args.end, series=args.series,
        benchmark_code=args.benchmark, price_basis=args.price_basis,
        batch_size=args.batch_size,
    )
    print(result)


if __name__ == "__main__":
    main()
