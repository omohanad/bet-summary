"""
Hey — cleaned this up before we ship it. Quick rundown of what changed and why:

1. Replaced the `iterrows()` loop with a vectorized groupby/aggregate. Same
   numbers come out, but it'll actually hold up once this is running against
   a full day of bets instead of 15 test rows — iterrows() gets painfully
   slow at scale.
2. Pulled the input/output paths out as CLI args (still default to
   bets.csv / report.json,and added basic validation
3. Added the `win_rate` field the client asked for, alongside margin.
"""

# --- Imports -----------------------------------------------------------
# argparse:  lets us accept the input/output file paths as command-line
#            arguments instead of hardcoding 'bets.csv' / 'report.json'.
# json:      for writing the final summary out as a JSON report.
# logging:   replaces the original print('done') with real log messages
#            (so this plays nicely if it's ever run inside a bigger pipeline).
# sys:       used to exit with a non-zero status code if something goes wrong.
# pathlib:   nicer, OS-independent way to handle file paths than raw strings.
# pandas:    does the actual CSV loading + aggregation work.
import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

# --- Logging setup ------------------------------------------------------
# Configures a basic logger that timestamps every message and tags it
# with a severity level (INFO, WARNING, ERROR). This is what we use
# instead of bare print() statements from here on.
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# The columns we absolutely need to find in the input CSV before we can
# do anything useful with it. Defined once here so it's easy to update
# in one place if the schema ever changes.
REQUIRED_COLUMNS = {"market", "stake", "payout"}


def load_bets(csv_path: Path) -> pd.DataFrame:
    """Read the bets CSV and make sure it actually looks like a bets CSV."""

    # Fail fast with a clear error instead of letting pandas throw a
    # confusing "file not found" traceback several layers deep.
    if not csv_path.exists():
        raise FileNotFoundError(f"Input file not found: {csv_path}")

    # Load the whole CSV into a DataFrame — one row per bet.
    df = pd.read_csv(csv_path)

    # Check that none of our required columns are missing. set subtraction
    # gives us exactly the columns we expected but didn't get.
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing required column(s): {sorted(missing)}")

    # Not necessarily an error — an empty file could be a legitimately
    # quiet day — but worth flagging so it doesn't go unnoticed.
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

    # Work on a copy so we never mutate the caller's original DataFrame —
    df = df.copy()

    # A "win" is any bet that paid out something. We compute this once as
    # its own column so it can be reused below for both the payout total
    # and the win-rate calculation, instead of repeating the > 0 check.
    df["is_win"] = df["payout"] > 0

    # This single groupby().agg() call replaces the entire iterrows() loop
    # from the original script. pandas does this in vectorized C code under
    # the hood, which is dramatically faster than looping row-by-row in
    # Python once you're past a handful of rows.
    #
    #   total_bets   -> count every row per market
    #   total_stake  -> sum the stake column per market
    #   total_payout -> sum only the payouts where payout > 0 (losing bets
    #                   contribute 0, same behavior as the original script)
    #   wins         -> count how many of those rows were winning bets
    #                   (used below to calculate win_rate)
    grouped = df.groupby("market").agg(
        total_bets=("market", "count"),
        total_stake=("stake", "sum"),
        total_payout=("payout", lambda s: s[s > 0].sum()),
        wins=("is_win", "sum"),
    )

    def safe_pct(numerator: float, denominator: float) -> float:
        return round(numerator / denominator * 100, 2) if denominator else 0.0

    # margin = (stake - payout) / stake * 100
    # i.e. what percentage of the total money staked the house kept.
    # .combine() runs safe_pct() row-by-row across the two columns.
    grouped["margin"] = (grouped["total_stake"] - grouped["total_payout"]).combine(
        grouped["total_stake"], lambda diff, stake: safe_pct(diff, stake)
    )

    # win_rate = wins / total_bets * 100
    # i.e. what percentage of bets in that market actually paid out.
    grouped["win_rate"] = grouped["wins"].combine(
        grouped["total_bets"], lambda wins, total: safe_pct(wins, total)
    )

    # "wins" was just a helper column to get win_rate — drop it so it
    # doesn't show up in the final report.
    grouped = grouped.drop(columns="wins")

    # Convert from a DataFrame (indexed by market) into a plain dict shaped
    # like {"Football": {"total_bets": 6, ...}, "Tennis": {...}, ...} —
    # this is the structure json.dump() expects for the report.
    return grouped.to_dict(orient="index")


def _json_default(obj):
    """Let json.dumps handle numpy's int64/float64 scalars cleanly."""
    # pandas/numpy aggregation results (like sums and counts) come back as
    # numpy types (np.int64, np.float64), which Python's built-in json
    # module doesn't know how to serialize on its own. .item() converts
    # a numpy scalar to the equivalent native Python int/float.
    if hasattr(obj, "item"):
        return obj.item()
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def write_report(summary: dict, output_path: Path) -> None:
    """Write the summary dict out as a formatted JSON report."""
    # indent=2 makes the output human-readable when someone opens report.json
    # directly. default=_json_default is what lets this succeed despite the
    # numpy types mentioned above.
    output_path.write_text(json.dumps(summary, indent=2, default=_json_default))
    logger.info("Report written to %s", output_path)


def main() -> None:
    # Set up the command-line interface. Both arguments are optional and
    # fall back to the original hardcoded filenames, so `python bet_summary.py`
    # with no arguments still behaves exactly like the original script did.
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

    # Wrap the actual work in a try/except so a bad file or bad schema
    # produces a clean error message and exit code 1, instead of a raw
    # Python traceback. Exit code 1 matters if this is ever run as a step
    # in an automated pipeline that checks for success/failure.
    try:
        df = load_bets(Path(args.input_csv))
        summary = summarize_by_market(df)
        write_report(summary, Path(args.output))
    except (FileNotFoundError, ValueError) as exc:
        logger.error(str(exc))
        sys.exit(1)

if __name__ == "__main__":
    main()