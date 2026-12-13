import io
import time
from datetime import datetime, timedelta

import pandas as pd
import requests
from fredapi import Fred


class RateFetchError(Exception):
    pass


_STALENESS_DAYS = 10
_REQUEST_TIMEOUT = 15
# Freddie Mac's full weekly PMMS history (the old historicalweeklydata.xls was removed in late 2026).
# Columns: date (M/D/YYYY), pmms30 (30-year fixed rate, %), pmms15 (15-year), then ARM columns.
_FREDDIE_MAC_URL = "https://www.freddiemac.com/pmms/docs/PMMS_history.csv"
# FRED sometimes fails for a moment (on 2026-12-07 it raised an error with no message), so retry before falling back.
_FRED_RETRY_DELAYS = (5, 20)   # seconds to wait before the 2nd and 3rd attempts


def _fred_series(api_key: str, series_id: str = "MORTGAGE30US", **kwargs) -> pd.Series:
    fred = Fred(api_key=api_key)
    for attempt, delay in enumerate((0,) + _FRED_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        try:
            return fred.get_series(series_id, **kwargs)
        except Exception as exc:
            if attempt == len(_FRED_RETRY_DELAYS):
                raise
            print(f"[mortgage-monitor] FRED attempt {attempt + 1} failed ({_describe(exc)}); retrying in "
                  f"{_FRED_RETRY_DELAYS[attempt]} s")


def _describe(exc: Exception) -> str:
    """Exception text that is never just 'None' (fredapi raises ValueError(None) on some server errors)."""
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text and text != "None" else f"{type(exc).__name__} (no details)"


def fetch_current_rate(api_key: str = "") -> dict:
    errors = []

    if api_key:
        try:
            return _fetch_from_fred(api_key)
        except Exception as exc:
            errors.append(f"FRED: {_describe(exc)}")

    try:
        return _fetch_from_freddie_mac()
    except Exception as exc:
        errors.append(f"Freddie Mac: {_describe(exc)}")

    raise RateFetchError(
        "All rate sources failed. Details:\n  " + "\n  ".join(errors)
    )


def fetch_15yr_rate(api_key: str = "") -> dict | None:
    """Latest 15-year fixed rate, same sources as the 30-year one. Returns None
    (after printing why) if no source has it: the 15-year scenario is extra
    information, so it must never stop the weekly report."""
    errors = []
    if api_key:
        try:
            series = _fred_series(api_key, "MORTGAGE15US").dropna()
            if series.empty:
                raise RateFetchError("MORTGAGE15US series is empty")
            return {
                "rate": round(float(series.iloc[-1]), 2),
                "date": series.index[-1].strftime("%Y-%m-%d"),
                "source": "FRED MORTGAGE15US (Freddie Mac PMMS)",
            }
        except Exception as exc:
            errors.append(f"FRED: {_describe(exc)}")
    try:
        df = _load_freddie_mac_df()
        series = df["rate_15yr"].dropna() if "rate_15yr" in df else pd.Series(dtype=float)
        if series.empty:
            raise RateFetchError("Freddie Mac PMMS file has no 15-year rates")
        return {
            "rate": round(float(series.iloc[-1]), 2),
            "date": pd.Timestamp(series.index[-1]).strftime("%Y-%m-%d"),
            "source": "Freddie Mac PMMS (direct download)",
        }
    except Exception as exc:
        errors.append(f"Freddie Mac: {_describe(exc)}")
    print("[mortgage-monitor] WARNING: no 15-year rate, leaving it out of the report: " + "; ".join(errors))
    return None


def fetch_rate_history(api_key: str = "", months: int = 12) -> pd.Series:
    start = (pd.Timestamp.today() - pd.DateOffset(months=months)).strftime("%Y-%m-%d")
    errors = []

    if api_key:
        try:
            return _fred_series(api_key, observation_start=start).dropna()
        except Exception as exc:
            errors.append(f"FRED history: {_describe(exc)}")

    try:
        df = _load_freddie_mac_df()
        return df["rate_30yr"].dropna().loc[start:]
    except Exception as exc:
        errors.append(f"Freddie Mac history: {_describe(exc)}")

    raise RateFetchError(
        "Could not fetch rate history. Details:\n  " + "\n  ".join(errors)
    )


def _fetch_from_fred(api_key: str) -> dict:
    series = _fred_series(api_key).dropna()
    if series.empty:
        raise RateFetchError("MORTGAGE30US series is empty")
    latest_date = series.index[-1]
    latest_rate = float(series.iloc[-1])
    _check_staleness(latest_date.to_pydatetime(), "FRED")
    return {
        "rate": round(latest_rate, 2),
        "date": latest_date.strftime("%Y-%m-%d"),
        "source": "FRED MORTGAGE30US (Freddie Mac PMMS)",
    }


def _fetch_from_freddie_mac() -> dict:
    df = _load_freddie_mac_df()
    latest = df["rate_30yr"].dropna()
    if latest.empty:
        raise RateFetchError("Freddie Mac PMMS file contains no rate data")
    latest_date = latest.index[-1]
    latest_rate = float(latest.iloc[-1])
    _check_staleness(
        latest_date.to_pydatetime() if hasattr(latest_date, "to_pydatetime") else latest_date,
        "Freddie Mac",
    )
    return {
        "rate": round(latest_rate, 2),
        "date": pd.Timestamp(latest_date).strftime("%Y-%m-%d"),
        "source": "Freddie Mac PMMS (direct download)",
    }


def _load_freddie_mac_df() -> pd.DataFrame:
    resp = requests.get(_FREDDIE_MAC_URL, timeout=_REQUEST_TIMEOUT)
    resp.raise_for_status()
    return _parse_freddie_mac_csv(resp.text)


def _parse_freddie_mac_csv(text: str) -> pd.DataFrame:
    raw = pd.read_csv(io.StringIO(text), dtype=str)
    raw.columns = [str(c).strip().lower() for c in raw.columns]
    if "date" not in raw.columns or "pmms30" not in raw.columns:
        raise RateFetchError(f"Freddie Mac PMMS file has unexpected columns: {list(raw.columns)[:6]}")
    df = pd.DataFrame({
        "date": pd.to_datetime(raw["date"].str.strip(), format="%m/%d/%Y", errors="coerce"),
        "rate_30yr": pd.to_numeric(raw["pmms30"].str.strip(), errors="coerce"),
    })
    if "pmms15" in raw.columns:
        df["rate_15yr"] = pd.to_numeric(raw["pmms15"].str.strip(), errors="coerce")
    return df.dropna(subset=["date"]).set_index("date").sort_index()


def _check_staleness(date: datetime, source: str) -> None:
    if isinstance(date, pd.Timestamp):
        date = date.to_pydatetime()
    age_days = (datetime.now() - date.replace(tzinfo=None)).days
    if age_days > _STALENESS_DAYS:
        print(
            f"[mortgage-monitor] WARNING: {source} data is {age_days} days old "
            f"(last observation: {date.date()}). The source may not have updated yet."
        )
