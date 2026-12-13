from unittest.mock import patch, MagicMock

from src.alert import send_alert


def test_no_url_does_nothing():
    with patch("src.alert.requests.post") as post:
        assert send_alert("", "t", "m") is False
    post.assert_not_called()


def test_posts_title_and_message():
    with patch("src.alert.requests.post", return_value=MagicMock()) as post:
        assert send_alert("http://ha/webhook", "Title", "Body") is True
    post.assert_called_once_with("http://ha/webhook", json={"title": "Title", "message": "Body"}, timeout=10)


def test_retries_and_never_raises():
    with patch("src.alert.requests.post", side_effect=OSError("down")) as post, patch("src.alert.time.sleep"):
        assert send_alert("http://ha/webhook", "t", "m") is False
    assert post.call_count == 3
