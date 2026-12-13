import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path


def _mock_config():
    return {
        "loan": {"balance": 800_000, "rate": 0.065, "remaining_months": 360},
        "refinance": {"new_term_months": 360, "closing_costs": 6_000, "break_even_threshold_months": 24},
        "email": {"smtp_host": "smtp.gmail.com", "smtp_port": 587, "smtp_user": "", "recipient": ""},
        "secrets": {"FRED_API_KEY": "", "SMTP_PASSWORD": ""},
    }


def test_run_dry_run(tmp_path):
    import src.report as report_module
    original_dir = report_module.REPORTS_DIR
    report_module.REPORTS_DIR = tmp_path

    rate_data = {"rate": 5.5, "date": "2025-08-07", "source": "FRED"}
    history = pd.Series(dtype=float)

    try:
        with patch("main.get_full_config", return_value=_mock_config()), \
             patch("main.fetch_current_rate", return_value=rate_data), \
             patch("main.fetch_15yr_rate", return_value={"rate": 4.9, "date": "2025-08-07", "source": "FRED"}), \
             patch("main.fetch_rate_history", return_value=history):
            from main import run
            run(dry_run=True)
    finally:
        report_module.REPORTS_DIR = original_dir

    assert (tmp_path / "latest.md").exists()
    assert "| Refinanced (15-yr fixed) |" in (tmp_path / "latest.md").read_text()


def test_run_exits_on_rate_fetch_failure():
    from src.rate_fetcher import RateFetchError
    with patch("main.get_full_config", return_value=_mock_config()), \
         patch("main.fetch_current_rate", side_effect=RateFetchError("fail")):
        from main import run
        with pytest.raises(SystemExit):
            run(dry_run=True)


def test_rate_fetch_failure_sends_phone_alert():
    from src.rate_fetcher import RateFetchError
    cfg = _mock_config()
    cfg["secrets"]["HA_WEBHOOK_URL"] = "http://localhost:8123/api/webhook/test"
    with patch("main.get_full_config", return_value=cfg), \
         patch("main.fetch_current_rate", side_effect=RateFetchError("All rate sources failed")), \
         patch("main.send_alert") as alert:
        from main import run
        with pytest.raises(SystemExit):
            run(dry_run=False)
    alert.assert_called_once()
    url, title, message = alert.call_args.args
    assert url == "http://localhost:8123/api/webhook/test"
    assert "All rate sources failed" in message


def test_dry_run_failure_sends_no_alert():
    from src.rate_fetcher import RateFetchError
    with patch("main.get_full_config", return_value=_mock_config()), \
         patch("main.fetch_current_rate", side_effect=RateFetchError("fail")), \
         patch("main.send_alert") as alert:
        from main import run
        with pytest.raises(SystemExit):
            run(dry_run=True)
    alert.assert_not_called()
