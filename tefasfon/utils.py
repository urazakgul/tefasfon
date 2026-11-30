from datetime import datetime
from rich.panel import Panel
from rich.text import Text

FUND_TYPE_CODES = {
    "SEC": "securities_mutuals",
    "PEN": "pension",
    "ETF": "exchange_traded",
    "RE": "real_estate_investment",
    "VC": "venture_capital_investment",
}
FUND_TYPE_LABELS = {v: k for k, v in FUND_TYPE_CODES.items()}

METRIC_LABELS = {
    "obs": "Observations",
    "cumulative_return": "Cumulative Return",
    "annualized_return": "Annualized Return",
    "annualized_volatility": "Annualized Volatility",
    "sharpe_ratio": "Sharpe Ratio",
    "max_drawdown": "Max Drawdown",
}

RET_NAME = "return"

_MESSAGES = {
    "rows_fetched": "Done. {} rows.",
    "saved_excel": "Saved to Excel file: {}",
    "all_done": "All operations completed successfully.",
    "invalid_fund_type": "Invalid fund type: '{}'. Valid values: {}",
    "invalid_date_format": "Invalid {} format. Expected: 'DD.MM.YYYY'",
    "start_date_gt_end": "Start date cannot be after end date.",
    "processing_date": "Processing {} ...",
    "required_columns_missing": "Required columns missing: '{}', '{}'",
}


def get_message(key: str, *args) -> str:
    template = _MESSAGES.get(key, key)
    return template.format(*args) if args else template


def parse_and_validate_dates(start_date_str: str, end_date_str: str):
    try:
        start_date = datetime.strptime(start_date_str, "%d.%m.%Y")
    except Exception:
        raise ValueError(get_message("invalid_date_format", "start date"))
    try:
        end_date = datetime.strptime(end_date_str, "%d.%m.%Y")
    except Exception:
        raise ValueError(get_message("invalid_date_format", "end date"))
    if start_date > end_date:
        raise ValueError(get_message("start_date_gt_end"))
    return start_date, end_date


def print_rich_panel(console, message: str, style: str = "bold yellow",
                     border_style: str = "bright_magenta"):
    panel = Panel(
        Text(message, style=style, justify="center"),
        title="[cyan]INFO",
        border_style=border_style,
    )
    console.print(panel)
