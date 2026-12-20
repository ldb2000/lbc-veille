import run


def test_parse_departements_empty():
    assert run.parse_departements("") == []
    assert run.parse_departements(None) == []


def test_parse_departements_json_list():
    assert run.parse_departements("[75, 33]") == [75, 33]


def test_parse_departements_invalid_returns_empty():
    assert run.parse_departements("garbage") == []


def test_run_once_creates_a_fresh_client_each_run(monkeypatch):
    import run

    created = []

    def fake_make(proxy_url):
        created.append(object())
        return created[-1]

    seen = []
    monkeypatch.setattr(run.scraper, "make_lbc_client", fake_make)
    monkeypatch.setattr(
        run.scraper, "run_scraper",
        lambda sb, client, targets, pages, proxy_mode: seen.append(client) or {"ok": True},
    )
    run.run_once(None, None, [], 2, "sans")
    run.run_once(None, None, [], 2, "sans")
    assert len(created) == 2 and seen == created


def test_run_once_reports_error_when_session_init_fails(monkeypatch):
    import run

    def boom(_proxy_url):
        raise RuntimeError("réseau KO")

    monkeypatch.setattr(run.scraper, "make_lbc_client", boom)
    stats = run.run_once(None, None, [], 2, "sans")
    assert stats["ok"] is False and stats["errors"] == 1


def test_next_delay_is_the_interval_without_block():
    import run

    assert run.next_delay_s(1, 0, rand=lambda a, b: 1.0) == 3600


def test_next_delay_doubles_per_consecutive_block_up_to_cap():
    import run

    delays = [run.next_delay_s(1, n, rand=lambda a, b: 1.0) for n in range(1, 6)]
    assert delays == [7200, 14400, 28800, 28800, 28800]


def test_next_delay_jitter_stays_within_bounds():
    import run

    for _ in range(200):
        assert 3600 * 0.85 <= run.next_delay_s(1, 0) <= 3600 * 1.15
