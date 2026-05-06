import argparse
import sys

from . import get_funds, get_portfolio, get_returns


def _add_common_args(parser, start_required=True, end_required=True):
    parser.add_argument(
        "--fund-type", "-t",
        required=True,
        choices=["SEC", "PEN", "ETF", "RE", "VC"],
        metavar="FUND_TYPE",
        help="Fund type: SEC (securities), PEN (pension), ETF, RE (real estate), VC (venture capital)",
    )
    parser.add_argument(
        "--start-date", "-s",
        required=start_required,
        metavar="DD.MM.YYYY",
        help="Start date",
    )
    parser.add_argument(
        "--end-date", "-e",
        required=end_required,
        metavar="DD.MM.YYYY",
        help="End date",
    )
    parser.add_argument(
        "--fund-codes", "-c",
        nargs="+",
        metavar="CODE",
        help="Filter by fund code(s)",
    )
    parser.add_argument(
        "--fund-title-contains", "-f",
        nargs="+",
        metavar="KEYWORD",
        help="Filter by keyword(s) in fund title",
    )
    parser.add_argument(
        "--save-to-excel", "-x",
        action="store_true",
        help="Save results to an Excel (.xlsx) file",
    )
    parser.add_argument(
        "--output", "-o",
        choices=["csv", "json"],
        help="Print results to stdout in the given format",
    )


def _emit(df, output):
    if output == "csv":
        print(df.to_csv(index=False), end="")
    elif output == "json":
        print(df.to_json(orient="records", force_ascii=False, indent=2))


def _cmd_funds(args):
    df = get_funds(
        fund_type=args.fund_type,
        start_date=args.start_date,
        end_date=args.end_date,
        fund_codes=args.fund_codes,
        fund_title_contains=args.fund_title_contains,
        save_to_excel=args.save_to_excel,
    )
    if args.output:
        _emit(df, args.output)


def _cmd_portfolio(args):
    df = get_portfolio(
        fund_type=args.fund_type,
        start_date=args.start_date,
        end_date=args.end_date,
        fund_codes=args.fund_codes,
        fund_title_contains=args.fund_title_contains,
        save_to_excel=args.save_to_excel,
    )
    if args.output:
        _emit(df, args.output)


def _cmd_returns(args):
    df = get_returns(
        fund_type=args.fund_type,
        basis=args.basis,
        start_date=args.start_date,
        end_date=args.end_date,
        fund_codes=args.fund_codes,
        fund_title_contains=args.fund_title_contains,
        save_to_excel=args.save_to_excel,
    )
    if args.output:
        _emit(df, args.output)


def main():
    parser = argparse.ArgumentParser(
        prog="tefasfon",
        description="Fetch fund data from TEFAS (Turkey Electronic Fund Trading Platform).",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    subparsers.required = True

    # --- funds ---
    funds_p = subparsers.add_parser(
        "funds",
        help="Fetch general fund information",
        description="Fetch general fund information (price, share count, portfolio size, etc.).",
    )
    _add_common_args(funds_p, start_required=True, end_required=True)
    funds_p.set_defaults(func=_cmd_funds)

    # --- portfolio ---
    portfolio_p = subparsers.add_parser(
        "portfolio",
        help="Fetch portfolio breakdown (asset allocation)",
        description="Fetch portfolio composition breakdown by asset class.",
    )
    _add_common_args(portfolio_p, start_required=True, end_required=True)
    portfolio_p.set_defaults(func=_cmd_portfolio)

    # --- returns ---
    returns_p = subparsers.add_parser(
        "returns",
        help="Fetch fund return data",
        description=(
            "Fetch fund return data.\n\n"
            "BASIS values:\n"
            "  RB  Return-based  (--start-date/--end-date optional)\n"
            "  SB  Size-based    (--start-date/--end-date required)\n"
            "  MB  Management fee-based  (--start-date/--end-date required)\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    returns_p.add_argument(
        "--basis", "-b",
        required=True,
        choices=["RB", "SB", "MB"],
        help="Calculation basis",
    )
    _add_common_args(returns_p, start_required=False, end_required=False)
    returns_p.set_defaults(func=_cmd_returns)

    args = parser.parse_args()

    try:
        args.func(args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
