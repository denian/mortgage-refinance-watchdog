import time

from web import auth


def test_token_round_trip():
    token = auth.make_token("pw")
    assert auth.token_valid(token, "pw")


def test_token_rejected_after_password_change():
    assert not auth.token_valid(auth.make_token("old"), "new")


def test_token_expires():
    now = time.time()
    token = auth.make_token("pw", now=now)
    assert auth.token_valid(token, "pw", now=now + auth.SESSION_SECONDS - 60)
    assert not auth.token_valid(token, "pw", now=now + auth.SESSION_SECONDS + 60)


def test_forged_or_tampered_tokens_rejected():
    expiry, sig = auth.make_token("pw").split(".")
    assert not auth.token_valid(f"{int(expiry) + 10_000}.{sig}", "pw")
    assert not auth.token_valid(f"{expiry}.{'0' * len(sig)}", "pw")
    assert not auth.token_valid("garbage", "pw")
    assert not auth.token_valid("", "pw")
    assert not auth.token_valid(None, "pw")


def test_no_password_configured_never_signs_in():
    assert not auth.password_matches("", "")
    assert not auth.token_valid(auth.make_token(""), "")


def test_password_matches_ignores_surrounding_spaces():
    assert auth.password_matches("  maple-river \n", "maple-river")
    assert not auth.password_matches("maple-rive", "maple-river")


def test_lockout_after_repeated_failures():
    client = "10.0.0.99"
    auth.clear_failures(client)
    now = time.time()
    for _ in range(auth.MAX_FAILURES - 1):
        auth.record_failure(client, now=now)
    assert not auth.locked_out(client, now=now)
    auth.record_failure(client, now=now)
    assert auth.locked_out(client, now=now)
    assert not auth.locked_out(client, now=now + auth.FAILURE_WINDOW + 1)
    auth.clear_failures(client)


def test_safe_next_only_allows_local_paths():
    assert auth.safe_next("/settings") == "/settings"
    assert auth.safe_next("/reports/2026-12-11?x=1") == "/reports/2026-12-11?x=1"
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "", None):
        assert auth.safe_next(bad) == "/"


def test_load_password_rereads_changed_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("WEB_PASSWORD=first\n")
    assert auth.load_password(env) == "first"
    env.write_text("WEB_PASSWORD=second-one\n")
    assert auth.load_password(env) == "second-one"
    assert auth.load_password(tmp_path / "missing.env") == ""
