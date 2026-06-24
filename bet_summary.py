"""
Hey — cleaned this up before we ship it. Quick rundown of what changed and why:

1. Replaced the `iterrows()` loop with a vectorized groupby/aggregate. Same
   numbers come out, but it'll actually hold up once this is running against
   a full day of bets instead of 15 test rows — iterrows() gets painfully
   slow at scale.
2. Pulled the input/output paths out as CLI args (still default to
   bets.csv / report.json, so nothing breaks for anyone running it the old way)
   and added basic validation so a missing file or bad column doesn't just
   blow up with a confusing pandas traceback.
3. Added the `win_rate` field the client asked for, alongside margin.

Let me know if you'd rather this get wired into the pipeline a different way.
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {"market", "stake", "payout"}


def load_bets(csv_path: Path) -> pd.DataFrame:
    """Read the bets CSV and make sure it actually looks like a bets CSV."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Input file not found: {csv_path}")

    df = pd.read_csv(csv_path)

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing required column(s): {sorted(missing)}")

    if df.empty:
        logger.warning("Input CSV has no rows — report will be empty.")

    return df


def summarize_by_market(df: pd.DataFrame) -> dict:
    """
    Group bets by market and compute, per market:
      - total_bets:    number of bets placed
      - total_stake:   sum of all stakes
      - total_payout:  sum of payouts on winning bets (payout > 0)
      - margin:        house margin, as a percentage of total stake
      - win_rate:      percentage of bets that paid out (payout > 0)
    """
    df = df.copy()
    df["is_win"] = df["payout"] > 0

    grouped = df.groupby("market").agg(
        total_bets=("market", "count"),
        total_stake=("stake", "sum"),
        total_payout=("payout", lambda s: s[s > 0].sum()),
        wins=("is_win", "sum"),
    )

    def safe_pct(numerator: float, denominator: float) -> float:
        return round(numerator / denominator * 100, 2) if denominator else 0.0

    grouped["margin"] = (grouped["total_stake"] - grouped["total_payout"]).combine(
        grouped["total_stake"], lambda diff, stake: safe_pct(diff, stake)
    )
    grouped["win_rate"] = grouped["wins"].combine(
        grouped["total_bets"], lambda wins, total: safe_pct(wins, total)
    )

    grouped = grouped.drop(columns="wins")
    return grouped.to_dict(orient="index")


def _json_default(obj):
    """Let json.dumps handle numpy's int64/float64 scalars cleanly."""
    if hasattr(obj, "item"):
        return obj.item()
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def write_report(summary: dict, output_path: Path) -> None:
    """Write the summary dict out as a formatted JSON report."""
    output_path.write_text(json.dumps(summary, indent=2, default=_json_default))
    logger.info("Report written to %s", output_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a per-market betting summary report from a bets CSV."
    )
    parser.add_argument(
        "input_csv", nargs="?", default="bets.csv",
        help="Path to the input CSV (default: bets.csv)",
    )
    parser.add_argument(
        "-o", "--output", default="report.json",
        help="Path for the output JSON report (default: report.json)",
    )
    args = parser.parse_args()

    try:
        df = load_bets(Path(args.input_csv))
        summary = summarize_by_market(df)
        write_report(summary, Path(args.output))
    except (FileNotFoundError, ValueError) as exc:
        logger.error(str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
