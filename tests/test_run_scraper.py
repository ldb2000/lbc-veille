"""run_scraper / make_lbc_client : empreinte TLS fixe, arrêt sur DataDome."""
from types import SimpleNamespace

import lbc
import pytest
from lbc.exceptions import DatadomeError

import scraper


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(scraper.time, "sleep", lambda *_: None)


def test_make_lbc_client_uses_mobile_fingerprint_and_single_retry(monkeypatch):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(scraper, "AndroidClient", FakeClient)
    scraper.make_lbc_client(None)
    assert captured["impersonate"] == "chrome_android"
    assert captured["max_retries"] == 1
    assert "proxy" not in captured

    captured.clear()
    scraper.make_lbc_client("http://u:p@proxy:1")
    assert isinstance(captured["proxy"], lbc.Proxy)
    assert captured["proxy"].url == "http://u:p@proxy:1"
    assert captured["impersonate"] == "chrome_android"


def test_android_client_always_generates_android_user_agent():
    client = object.__new__(scraper.AndroidClient)  # sans __init__ : pas d'appel réseau
    for _ in range(100):
        assert client._generate_user_agent().startswith("LBC;Android;")


def test_make_lbc_client_returns_a_new_client_each_call(monkeypatch):
    monkeypatch.setattr(scraper, "AndroidClient", lambda **_k: object())
    assert scraper.make_lbc_client(None) is not scraper.make_lbc_client(None)


def _ad(i):
    return SimpleNamespace(
        id=i, url=f"https://lbc/{i}", subject=f"Moto {i}", body="", price=1000 + i,
        attributes={}, location=None, images=[], is_pro=False,
        first_publication_date="2026-06-01T00:00:00Z",
    )


class FakeSb:
    """Supabase factice : aucune annonce existante, insert = no-op."""

    def table(self, _name):
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, *_a):
        return self

    def in_(self, *_a):
        return self

    def execute(self):
        return SimpleNamespace(data=[], count=0)

    def insert(self, _d):
        return self

    def update(self, _d):
        return self


def test_run_scraper_stops_whole_run_on_datadome_in_search():
    calls = {"search": 0, "get_ad": 0}

    class Client:
        def search(self, **_k):
            calls["search"] += 1
            raise DatadomeError("blocked")

        def get_ad(self, _id):
            calls["get_ad"] += 1
            return _ad(_id)

    depts = [lbc.Department.PARIS, lbc.Department.GIRONDE]
    stats = scraper.run_scraper(FakeSb(), Client(), depts, pages=3)
    assert calls["search"] == 1          # pas de page 2, pas de 2e département
    assert calls["get_ad"] == 0
    assert stats["blocked"] is True
    assert stats["ok"] is False
    assert stats["errors"] == 1


def test_run_scraper_stops_on_datadome_in_get_ad():
    calls = {"search": 0, "get_ad": 0}

    class Client:
        def search(self, **_k):
            calls["search"] += 1
            return SimpleNamespace(ads=[_ad(1), _ad(2), _ad(3)])

        def get_ad(self, ad_id):
            calls["get_ad"] += 1
            if ad_id == 2:
                raise DatadomeError("blocked")
            return _ad(ad_id)

    stats = scraper.run_scraper(FakeSb(), Client(), [lbc.Department.PARIS], pages=2)
    assert calls["search"] == 1
    assert calls["get_ad"] == 2          # arrêt dès la 2e fiche
    assert stats["blocked"] is True
    assert stats["new"] == 1             # la 1re fiche a bien été insérée


def test_run_scraper_normal_run_not_blocked():
    class Client:
        def search(self, page, **_k):
            return SimpleNamespace(ads=[_ad(1)] if page == 1 else [])

        def get_ad(self, ad_id):
            return _ad(ad_id)

    stats = scraper.run_scraper(FakeSb(), Client(), [lbc.Department.PARIS], pages=2)
    assert stats["blocked"] is False
    assert stats["ok"] is True
    assert stats["new"] == 1


class KnownSb(FakeSb):
    """Supabase factice où certaines annonces existent déjà."""

    def __init__(self, known):
        self.known = known

    def execute(self):
        rows = [{"id": i, "lbc_id": i, "prix": 1000 + i, "prix_historique": []} for i in self.known]
        return SimpleNamespace(data=rows, count=len(rows))


def test_run_scraper_visits_only_new_ads():
    visited = []

    class Client:
        def search(self, page, **_k):
            return SimpleNamespace(ads=[_ad(1), _ad(2), _ad(3)] if page == 1 else [])

        def get_ad(self, ad_id):
            visited.append(ad_id)
            return _ad(ad_id)

    scraper.run_scraper(KnownSb({1, 3}), Client(), [lbc.Department.PARIS], pages=2)
    assert visited == [2]


def test_run_scraper_stops_without_visiting_ads_when_supabase_fails():
    calls = {"search": 0, "get_ad": 0}

    class BrokenSb:
        def table(self, _name):
            raise RuntimeError("permission denied")

    class Client:
        def search(self, **_k):
            calls["search"] += 1
            return SimpleNamespace(ads=[_ad(1), _ad(2)])

        def get_ad(self, ad_id):
            calls["get_ad"] += 1
            return _ad(ad_id)

    depts = [lbc.Department.PARIS, lbc.Department.GIRONDE]
    stats = scraper.run_scraper(BrokenSb(), Client(), depts, pages=3)
    assert calls == {"search": 1, "get_ad": 0}
    assert stats["ok"] is False
    assert stats["errors"] == 1
    assert stats["blocked"] is False
