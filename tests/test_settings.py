import importlib.util
from pathlib import Path

import dotenv

SETTINGS_PATH = Path(__file__).resolve().parent.parent / 'settings.py'


def load_fresh_settings():
    """Run settings.py again as a separate module, leaving the shared one alone."""
    spec = importlib.util.spec_from_file_location('settings_fresh', SETTINGS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_site_url_falls_back_to_the_vercel_domain(monkeypatch):
    # The local .env must not fill the variables back in.
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: False)
    monkeypatch.delenv('SITE_URL', raising=False)
    monkeypatch.delenv('VERCEL_PROJECT_PRODUCTION_URL', raising=False)

    fresh = load_fresh_settings()

    assert fresh.SITE_URL == 'https://portfolio-fawn-nine-u0ag9g09fr.vercel.app'
    assert fresh.SITE_URL == fresh.DEFAULT_SITE_URL


def test_site_url_follows_the_vercel_production_domain(monkeypatch):
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: False)
    monkeypatch.delenv('SITE_URL', raising=False)
    monkeypatch.setenv('VERCEL_PROJECT_PRODUCTION_URL', 'example.com')

    assert load_fresh_settings().SITE_URL == 'https://example.com'


def test_an_explicit_site_url_wins(monkeypatch):
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: False)
    monkeypatch.setenv('SITE_URL', 'https://site.example')
    monkeypatch.setenv('VERCEL_PROJECT_PRODUCTION_URL', 'example.com')

    assert load_fresh_settings().SITE_URL == 'https://site.example'


def test_search_console_verification_is_empty_by_default(monkeypatch):
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: False)
    monkeypatch.delenv('GOOGLE_SITE_VERIFICATION', raising=False)

    assert load_fresh_settings().GOOGLE_SITE_VERIFICATION == ''


def test_search_console_verification_reads_the_environment(monkeypatch):
    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: False)
    monkeypatch.setenv('GOOGLE_SITE_VERIFICATION', '  abc-123  ')

    assert load_fresh_settings().GOOGLE_SITE_VERIFICATION == 'abc-123'
