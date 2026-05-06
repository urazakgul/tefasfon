import calendar
import re
import time
from datetime import datetime
import pandas as pd
from rich.console import Console
from curl_cffi import requests as cr

from .utils import (
    FUND_TYPE_CODES,
    get_message,
    parse_and_validate_dates,
    print_rich_panel,
)

_API_ENDPOINT = {
    "general_information": "https://www.tefas.gov.tr/api/funds/fonGnlBlgSiraliGetir",
    "portfolio_breakdown": "https://www.tefas.gov.tr/api/funds/dagilimSiraliGetirT",
    "returns_rb": "https://www.tefas.gov.tr/api/funds/fonGetiriBazliBilgiGetir",
    "returns_sb": "https://www.tefas.gov.tr/api/funds/fonBuyuklukBazliBilgiGetir",
    "returns_mb": "https://www.tefas.gov.tr/api/funds/fonYonetimBazliBilgiGetir",
}

_FUND_TIPI = {
    "SEC": "YAT",
    "PEN": "EMK",
    "ETF": "BYF",
    "RE": "GYF",
    "VC": "GSYF",
}

_FUND_PORTAL = {
    "SEC": "https://www.tefas.gov.tr/tr/fon-verileri",
    "PEN": "https://www.tefas.gov.tr/tr/fon-verileri",
    "ETF": "https://www.tefas.gov.tr/tr/fon-verileri",
    "RE": "https://www.tefas.gov.tr/tr/gayrimenkul-fonlari",
    "VC": "https://www.tefas.gov.tr/tr/girisim-sermayesi-fonlari",
}

_FUND_URL_PARAM = {
    "SEC": "YAT",
    "PEN": "EMK",
    "ETF": "BYF",
    "RE": None,
    "VC": None,
}

_PAGE_SIZE = 1000
_PAGE_DELAY = 2.0
_RETRY_DELAY = 45.0
_MAX_RETRIES = 3
_CHUNK_DELAY = 30.0

_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def _validate_fund_type(fund_type: str) -> str:
    ft = fund_type.upper()
    if ft not in FUND_TYPE_CODES:
        raise ValueError(get_message("invalid_fund_type", ft, list(FUND_TYPE_CODES.keys())))
    return ft


def _monthly_chunks(start_dt: datetime, end_dt: datetime):
    current = start_dt.replace(day=1)
    while current <= end_dt:
        last_day = calendar.monthrange(current.year, current.month)[1]
        chunk_end = current.replace(day=last_day)
        chunk_start = max(current, start_dt)
        if chunk_end > end_dt:
            chunk_end = end_dt
        yield chunk_start, chunk_end
        if current.month == 12:
            current = current.replace(year=current.year + 1, month=1, day=1)
        else:
            current = current.replace(month=current.month + 1, day=1)


def _new_session(portal_url: str, start_iso: str, end_iso: str, fund_url_param: str = None) -> cr.Session:
    session = cr.Session(impersonate="chrome131")
    session.headers.update({
        "User-Agent": _CHROME_UA,
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
    })
    if fund_url_param:
        url = f"{portal_url}?fundType={fund_url_param}&startDate={start_iso}&endDate={end_iso}"
    else:
        url = portal_url
    session.get(
        url,
        headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
        timeout=30,
    )
    return session


def _get_all_pages(session: cr.Session, endpoint: str,
                   base_payload: dict, portal_url: str,
                   start_iso: str, end_iso: str) -> list:
    all_rows = []
    bas_sira = 1
    total_pages = None
    page = 1
    post_headers = {
        "Content-Type": "application/json",
        "Referer": f"{portal_url}?startDate={start_iso}&endDate={end_iso}",
        "Origin": "https://www.tefas.gov.tr",
    }

    while True:
        payload = {**base_payload, "basSira": bas_sira, "bitSira": bas_sira + _PAGE_SIZE - 1}

        body = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = session.post(endpoint, json=payload, headers=post_headers, timeout=30)
                if resp.text.strip():
                    try:
                        body = resp.json()
                        break
                    except Exception:
                        pass
            except Exception:
                pass
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_DELAY)

        if body is None:
            break
        if body.get("errorCode") or body.get("errorMessage"):
            break

        if total_pages is None:
            total_pages = body.get("toplamSayfa") or body.get("totalPages") or 1

        rows = None
        for key in ("resultList", "data", "Data", "result", "Result", "rows", "items"):
            if isinstance(body.get(key), list):
                rows = body[key]
                break
        if rows is None:
            rows = body if isinstance(body, list) else []

        all_rows.extend(rows)
        if page >= total_pages or len(rows) < _PAGE_SIZE:
            break

        bas_sira += _PAGE_SIZE
        page += 1
        time.sleep(_PAGE_DELAY)

    return all_rows


def _apply_filters(df: pd.DataFrame, fund_codes: list, fund_title_contains: list) -> pd.DataFrame:
    if fund_codes:
        code_cols = [c for c in df.columns if "fonkodu" in c.lower() or "fon_kodu" in c.lower()]
        if code_cols:
            df = df[df[code_cols[0]].isin(fund_codes)]

    if fund_title_contains:
        title_cols = [c for c in df.columns
                      if any(k in c.lower() for k in ("fonunvani", "fon_unvani", "fonad", "unvan"))]
        if title_cols:
            col = title_cols[0]
            mask = pd.Series(False, index=df.index)
            for term in fund_title_contains:
                t = (str(term) if term is not None else "").strip()
                if not t:
                    continue
                pattern = fr"(?<!\w){re.escape(t)}(?!\w)"
                mask |= df[col].astype(str).str.contains(pattern, case=False, regex=True, na=False)
            df = df[mask]

    return df


def _chunked_get(fund_type: str, endpoint_key: str, start_date: str, end_date: str,
                 fund_codes: list, fund_title_contains: list, save_to_excel: bool,
                 excel_suffix: str) -> pd.DataFrame:
    console = Console()
    ft = _validate_fund_type(fund_type)
    fund_type_label = FUND_TYPE_CODES[ft]
    fon_tipi = _FUND_TIPI[ft]
    portal_url = _FUND_PORTAL[ft]
    fund_url_param = _FUND_URL_PARAM[ft]
    endpoint = _API_ENDPOINT[endpoint_key]

    start_dt, end_dt = parse_and_validate_dates(start_date, end_date)
    excel_filename = f"tefas_{fund_type_label}_{excel_suffix}_{start_dt.strftime('%Y%m%d')}_{end_dt.strftime('%Y%m%d')}.xlsx"

    print_rich_panel(console, get_message("processing_date", f"{start_date} - {end_date}"), style="bold yellow")

    chunks = list(_monthly_chunks(start_dt, end_dt))
    all_rows = []

    for i, (chunk_start, chunk_end) in enumerate(chunks):
        chunk_start_iso = chunk_start.strftime("%Y-%m-%d")
        chunk_end_iso = chunk_end.strftime("%Y-%m-%d")
        chunk_start_api = chunk_start.strftime("%Y%m%d")
        chunk_end_api = chunk_end.strftime("%Y%m%d")

        if len(chunks) > 1:
            print_rich_panel(console, f"Getting {chunk_start.strftime('%b %Y')} ({i + 1}/{len(chunks)}) ...", style="yellow")
        else:
            print_rich_panel(console, "Getting data from API...", style="yellow")

        session = _new_session(portal_url, chunk_start_iso, chunk_end_iso, fund_url_param)

        base_payload = {
            "fonTipi": fon_tipi, "fonKodu": None, "aramaMetni": None,
            "fonTurKod": None, "fonGrubu": None, "sfonTurKod": None,
            "basTarih": chunk_start_api, "bitTarih": chunk_end_api,
            "basSira": 1, "bitSira": _PAGE_SIZE,
            "fonTurAciklama": None, "dil": "TR", "kurucuKod": None,
        }

        rows = _get_all_pages(session, endpoint, base_payload, portal_url, chunk_start_iso, chunk_end_iso)
        all_rows.extend(rows)

        if i < len(chunks) - 1:
            time.sleep(_CHUNK_DELAY)

    final_df = pd.DataFrame(all_rows) if all_rows else pd.DataFrame()

    if not final_df.empty:
        final_df.columns = [str(c).strip() for c in final_df.columns]
        final_df = final_df.drop(columns=["rn"], errors="ignore")
        final_df = _apply_filters(final_df, fund_codes, fund_title_contains)

    print_rich_panel(console, get_message("rows_fetched", final_df.shape[0]), style="green")

    if save_to_excel and not final_df.empty:
        final_df.to_excel(excel_filename, index=False)
        print_rich_panel(console, get_message("saved_excel", excel_filename), style="bold cyan")

    print_rich_panel(console, get_message("all_done"), style="bold green")
    return final_df


def _fetch_subscription_status(ft: str, start_iso: str, end_iso: str) -> dict:
    console = Console()
    fon_tipi = _FUND_TIPI[ft]
    portal_url = _FUND_PORTAL[ft]
    fund_url_param = _FUND_URL_PARAM[ft]
    endpoint = _API_ENDPOINT["returns_mb"]

    print_rich_panel(console, "Fetching subscription status from TEFAS...", style="yellow")

    session = _new_session(portal_url, start_iso, end_iso, fund_url_param)

    base_payload = {
        "fonTipi": fon_tipi, "fonKodu": None, "aramaMetni": None,
        "fonTurKod": None, "fonGrubu": None, "sfonTurKod": None,
        "basTarih": start_iso.replace("-", ""), "bitTarih": end_iso.replace("-", ""),
        "basSira": 1, "bitSira": _PAGE_SIZE,
        "fonTurAciklama": None, "dil": "TR", "kurucuKod": None,
    }

    post_headers = {
        "Content-Type": "application/json",
        "Referer": f"{portal_url}?startDate={start_iso}&endDate={end_iso}",
        "Origin": "https://www.tefas.gov.tr",
    }

    status_map = {}
    bas_sira = 1
    page = 1
    total_pages = None

    while True:
        payload = {**base_payload, "basSira": bas_sira, "bitSira": bas_sira + _PAGE_SIZE - 1}

        body = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = session.post(endpoint, json=payload, headers=post_headers, timeout=30)
                if resp.text.strip():
                    try:
                        body = resp.json()
                        break
                    except Exception:
                        pass
            except Exception:
                pass
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_DELAY)

        if body is None:
            break

        if body.get("errorCode") or body.get("errorMessage"):
            break

        if total_pages is None:
            total_pages = body.get("toplamSayfa") or body.get("totalPages") or 1

        rows = None
        for key in ("resultList", "data", "Data", "result", "Result", "rows", "items"):
            if isinstance(body.get(key), list):
                rows = body[key]
                break
        if rows is None:
            rows = body if isinstance(body, list) else []

        for row in rows:
            code = row.get("fonKodu")
            durum = row.get("tefasDurum")
            if code is not None and durum is not None:
                status_map[code] = "Açık" if durum else "Kapalı"

        if page >= total_pages or len(rows) < _PAGE_SIZE:
            break

        bas_sira += _PAGE_SIZE
        page += 1
        time.sleep(_PAGE_DELAY)

    return status_map


def get_funds(
    fund_type: str,
    start_date: str,
    end_date: str,
    fund_codes: list = None,
    fund_title_contains: list = None,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    df = _chunked_get(fund_type, "general_information", start_date, end_date,
                      fund_codes, fund_title_contains, save_to_excel, "general_information")

    if df.empty:
        return df

    ft = _validate_fund_type(fund_type)
    start_dt, end_dt = parse_and_validate_dates(start_date, end_date)
    start_iso = start_dt.strftime("%Y-%m-%d")
    end_iso = end_dt.strftime("%Y-%m-%d")

    status_map = _fetch_subscription_status(ft, start_iso, end_iso)

    code_cols = [c for c in df.columns if "fonkodu" in c.lower() or "fon_kodu" in c.lower()]
    if code_cols:
        df["tefasDurum"] = df[code_cols[0]].map(status_map).fillna("Bilinmiyor")

    return df


def get_portfolio(
    fund_type: str,
    start_date: str,
    end_date: str,
    fund_codes: list = None,
    fund_title_contains: list = None,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    return _chunked_get(fund_type, "portfolio_breakdown", start_date, end_date,
                        fund_codes, fund_title_contains, save_to_excel, "portfolio_breakdown")


def get_returns(
    fund_type: str,
    basis: str,
    start_date: str = None,
    end_date: str = None,
    fund_codes: list = None,
    fund_title_contains: list = None,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    console = Console()
    ft = _validate_fund_type(fund_type)
    b = basis.upper()

    if b not in ("RB", "SB", "MB"):
        raise ValueError(f"Invalid basis: '{b}'. Valid values: ['RB', 'SB', 'MB']")

    fund_type_label = FUND_TYPE_CODES[ft]
    fon_tipi = _FUND_TIPI[ft]
    portal_url = _FUND_PORTAL[ft]
    fund_url_param = _FUND_URL_PARAM[ft]

    if b == "RB":
        endpoint = _API_ENDPOINT["returns_rb"]

        if start_date and end_date:
            start_dt, end_dt = parse_and_validate_dates(start_date, end_date)
            start_iso = start_dt.strftime("%Y-%m-%d")
            end_iso = end_dt.strftime("%Y-%m-%d")
            start_api = start_dt.strftime("%Y%m%d")
            end_api = end_dt.strftime("%Y%m%d")
            excel_filename = f"tefas_{fund_type_label}_returns_rb_{start_dt.strftime('%Y%m%d')}_{end_dt.strftime('%Y%m%d')}.xlsx"
            print_rich_panel(console, get_message("processing_date", f"{start_date} - {end_date}"), style="bold yellow")
            base_payload = {
                "dil": "TR", "fonTipi": fon_tipi, "kurucuKodu": None,
                "sfonTurKod": None, "fonTurAciklama": None, "islem": 1,
                "fonTurKod": None, "fonGrubu": None,
                "donemGetiri1a": "0", "donemGetiri3a": "0", "donemGetiri6a": "0",
                "donemGetiri1y": "0", "donemGetiriyb": "0", "donemGetiri3y": "0", "donemGetiri5y": "0",
                "basTarih": start_api, "bitTarih": end_api, "calismaTipi": 1, "getiriOrani": "1",
            }
        else:
            start_iso = end_iso = datetime.now().strftime("%Y-%m-%d")
            excel_filename = f"tefas_{fund_type_label}_returns_rb.xlsx"
            print_rich_panel(console, "Getting return-based data from API...", style="bold yellow")
            base_payload = {
                "dil": "TR", "fonTipi": fon_tipi, "kurucuKodu": None,
                "sfonTurKod": None, "fonTurAciklama": None, "islem": 1,
                "fonTurKod": None, "fonGrubu": None,
                "donemGetiri1a": "1", "donemGetiri3a": "1", "donemGetiri6a": "1",
                "donemGetiri1y": "1", "donemGetiriyb": "1", "donemGetiri3y": "1", "donemGetiri5y": "1",
                "basTarih": None, "bitTarih": None, "calismaTipi": 2, "getiriOrani": "1",
            }

        session = _new_session(portal_url, start_iso, end_iso, fund_url_param)
        rows = _get_all_pages(session, endpoint, base_payload, portal_url, start_iso, end_iso)

    else:  # SB or MB
        label = b.lower()
        if not start_date or not end_date:
            raise ValueError(f"start_date and end_date are required for basis='{b}'")

        endpoint = _API_ENDPOINT[f"returns_{label}"]
        start_dt, end_dt = parse_and_validate_dates(start_date, end_date)
        excel_filename = f"tefas_{fund_type_label}_returns_{label}_{start_dt.strftime('%Y%m%d')}_{end_dt.strftime('%Y%m%d')}.xlsx"

        print_rich_panel(console, get_message("processing_date", f"{start_date} - {end_date}"), style="bold yellow")

        chunks = list(_monthly_chunks(start_dt, end_dt))
        rows = []

        for i, (chunk_start, chunk_end) in enumerate(chunks):
            chunk_start_iso = chunk_start.strftime("%Y-%m-%d")
            chunk_end_iso = chunk_end.strftime("%Y-%m-%d")
            chunk_start_api = chunk_start.strftime("%Y%m%d")
            chunk_end_api = chunk_end.strftime("%Y%m%d")

            if len(chunks) > 1:
                print_rich_panel(console, f"Getting {chunk_start.strftime('%b %Y')} ({i + 1}/{len(chunks)}) ...", style="yellow")
            else:
                print_rich_panel(console, "Getting data from API...", style="yellow")

            session = _new_session(portal_url, chunk_start_iso, chunk_end_iso, fund_url_param)

            base_payload = {
                "fonTipi": fon_tipi, "fonKodu": None, "aramaMetni": None,
                "fonTurKod": None, "fonGrubu": None, "sfonTurKod": None,
                "basTarih": chunk_start_api, "bitTarih": chunk_end_api,
                "basSira": 1, "bitSira": _PAGE_SIZE,
                "fonTurAciklama": None, "dil": "TR", "kurucuKod": None,
            }

            chunk_rows = _get_all_pages(session, endpoint, base_payload, portal_url, chunk_start_iso, chunk_end_iso)
            rows.extend(chunk_rows)

            if i < len(chunks) - 1:
                time.sleep(_CHUNK_DELAY)

    final_df = pd.DataFrame(rows) if rows else pd.DataFrame()

    if not final_df.empty:
        final_df.columns = [str(c).strip() for c in final_df.columns]
        final_df = final_df.drop(columns=["rn"], errors="ignore")
        final_df = _apply_filters(final_df, fund_codes, fund_title_contains)

    print_rich_panel(console, get_message("rows_fetched", final_df.shape[0]), style="green")

    if save_to_excel and not final_df.empty:
        final_df.to_excel(excel_filename, index=False)
        print_rich_panel(console, get_message("saved_excel", excel_filename), style="bold cyan")

    print_rich_panel(console, get_message("all_done"), style="bold green")
    return final_df
