import pytest
import pandas as pd
from unittest.mock import patch, MagicMock
from src.rate_fetcher import fetch_current_rate, fetch_15yr_rate, fetch_rate_history, RateFetchError


def _make_fred_series(rate=6.72, date="2025-08-07"):
    idx = pd.DatetimeIndex([date])
    return pd.Series([rate], index=idx)


def test_fetch_current_rate_fred_success():
    mock_fred = MagicMock()
    mock_fred.get_series.return_value = _make_fred_series(6.72, "2025-08-07")
    with patch("src.rate_fetcher.Fred", return_value=mock_fred):
        result = fetch_current_rate(api_key="fake_key")
    assert result["rate"] == 6.72
    assert result["date"] == "2025-08-07"
    assert "FRED" in result["source"]


def test_fetch_current_rate_falls_back_on_fred_error():
    mock_fred = MagicMock()
    mock_fred.get_series.side_effect = Exception("network error")

    mock_df = pd.DataFrame(
        {"date": ["2025-08-07"], "rate_30yr": [6.55]}
    ).assign(date=lambda df: pd.to_datetime(df["date"])).set_index("date")

    with patch("src.rate_fetcher.Fred", return_value=mock_fred), \
         patch("src.rate_fetcher.time.sleep"), \
         patch("src.rate_fetcher._load_freddie_mac_df", return_value=mock_df):
        result = fetch_current_rate(api_key="fake_key")
    assert result["rate"] == 6.55
    assert "Freddie Mac" in result["source"]
    assert mock_fred.get_series.call_count == 3   # first try + 2 retries before falling back


def test_fetch_current_rate_no_key_uses_freddie_mac():
    mock_df = pd.DataFrame(
        {"date": ["2025-08-07"], "rate_30yr": [6.55]}
    ).assign(date=lambda df: pd.to_datetime(df["date"])).set_index("date")

    with patch("src.rate_fetcher._load_freddie_mac_df", return_value=mock_df):
        result = fetch_current_rate(api_key="")
    assert result["rate"] == 6.55


def test_fetch_current_rate_all_fail_raises():
    with patch("src.rate_fetcher._load_freddie_mac_df", side_effect=Exception("fail")):
        with pytest.raises(RateFetchError):
            fetch_current_rate(api_key="")


def test_fetch_rate_history_fred():
    idx = pd.date_range("2025-01-01", periods=4, freq="W")
    mock_series = pd.Series([6.8, 6.9, 6.7, 6.72], index=idx)
    mock_fred = MagicMock()
    mock_fred.get_series.return_value = mock_series
    with patch("src.rate_fetcher.Fred", return_value=mock_fred):
        history = fetch_rate_history(api_key="fake_key", months=12)
    assert len(history) == 4


def test_fred_retries_then_succeeds():
    mock_fred = MagicMock()
    mock_fred.get_series.side_effect = [ValueError(None), _make_fred_series(7.21, "2026-12-03")]
    with patch("src.rate_fetcher.Fred", return_value=mock_fred), patch("src.rate_fetcher.time.sleep") as sleep:
        result = fetch_current_rate(api_key="fake_key")
    assert result["rate"] == 7.21
    assert "FRED" in result["source"]
    sleep.assert_called_once_with(5)


def test_all_fail_message_never_just_none():
    mock_fred = MagicMock()
    mock_fred.get_series.side_effect = ValueError(None)
    with patch("src.rate_fetcher.Fred", return_value=mock_fred), patch("src.rate_fetcher.time.sleep"), \
         patch("src.rate_fetcher._load_freddie_mac_df", side_effect=Exception("404")):
        with pytest.raises(RateFetchError) as err:
            fetch_current_rate(api_key="fake_key")
    assert "FRED: ValueError (no details)" in str(err.value)


def test_parse_freddie_mac_csv():
    from src.rate_fetcher import _parse_freddie_mac_csv
    text = ("date,pmms30,pmms30p,pmms15,pmms15p,pmms51,pmms51p,pmms51m,pmms51spread\n"
            "4/2/1971,7.33, ,,,,,,\n11/25/2026,7.21,,6.54,,,,,\n12/3/2026,7.21,,6.5,,,,,\n")
    df = _parse_freddie_mac_csv(text)
    assert list(df.columns) == ["rate_30yr", "rate_15yr"]
    assert df["rate_15yr"].iloc[-1] == 6.5
    assert df.index[-1] == pd.Timestamp("2026-12-03")
    assert df["rate_30yr"].iloc[-1] == 7.21
    assert df.index[0] == pd.Timestamp("1971-04-02")


def test_parse_freddie_mac_csv_rejects_unexpected_layout():
    from src.rate_fetcher import _parse_freddie_mac_csv
    with pytest.raises(RateFetchError):
        _parse_freddie_mac_csv("week,rate\n1/1/2026,7\n")


def test_fetch_15yr_rate_from_fred():
    mock_fred = MagicMock()
    mock_fred.get_series.return_value = _make_fred_series(6.51, "2026-12-10")
    with patch("src.rate_fetcher.Fred", return_value=mock_fred):
        result = fetch_15yr_rate(api_key="fake_key")
    assert result == {"rate": 6.51, "date": "2026-12-10", "source": "FRED MORTGAGE15US (Freddie Mac PMMS)"}
    assert mock_fred.get_series.call_args[0][0] == "MORTGAGE15US"


def test_fetch_15yr_rate_falls_back_to_freddie_mac():
    df = pd.DataFrame({"rate_30yr": [7.2], "rate_15yr": [6.5]}, index=pd.DatetimeIndex(["2026-12-10"]))
    with patch("src.rate_fetcher._load_freddie_mac_df", return_value=df):
        result = fetch_15yr_rate(api_key="")
    assert result["rate"] == 6.5
    assert "Freddie Mac" in result["source"]


def test_fetch_15yr_rate_returns_none_when_unavailable():
    with patch("src.rate_fetcher._load_freddie_mac_df", side_effect=Exception("404")):
        assert fetch_15yr_rate(api_key="") is None
