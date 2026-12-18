import pytest

from src.tools.free_job_sources import (
    _extract_arbeitnow_jobs,
    _extract_remotive_jobs,
    _matches_market,
    _normalize_arbeitnow,
    _normalize_remotive,
)


def test_extract_arbeitnow_feed_and_next_page():
    jobs, next_url = _extract_arbeitnow_jobs({
        "data": [{"title": "Python Developer"}],
        "links": {"next": "https://example.test/page/2"},
    })
    assert jobs == [{"title": "Python Developer"}]
    assert next_url == "https://example.test/page/2"


def test_extract_remotive_jobs():
    jobs = [{"title": "AI Engineer"}]
    assert _extract_remotive_jobs({"jobs": jobs}) == jobs


def test_reject_malformed_provider_payloads():
    with pytest.raises(ValueError, match="Arbeitnow"):
        _extract_arbeitnow_jobs({"data": "not-a-list"})
    with pytest.raises(ValueError, match="Remotive"):
        _extract_remotive_jobs({"jobs": None})


def test_normalize_arbeitnow_job():
    job = _normalize_arbeitnow({
        "title": "Junior Python Backend Developer",
        "company_name": "Example Ltd",
        "description": "<p>Build Python APIs.</p>",
        "location": "Berlin, Germany",
        "remote": False,
        "url": "https://arbeitnow.com/jobs/example",
    }, "Europe")
    assert job is not None
    assert job["platform"] == "arbeitnow"
    assert job["location"] == "Berlin, Germany"
    assert job["description"] == "Build Python APIs."


def test_normalize_remotive_job_and_source():
    job = _normalize_remotive({
        "title": "AI Automation Engineer",
        "company_name": "Example Inc",
        "description": "<p>Build LLM agents.</p>",
        "candidate_required_location": "Worldwide",
        "url": "https://remotive.com/remote-jobs/example",
    })
    assert job is not None
    assert job["platform"] == "remotive"
    assert job["is_remote"] is True
    assert job["location"] == "Worldwide"


def test_excludes_senior_and_irrelevant_roles():
    assert _normalize_remotive({
        "title": "Senior Python Engineer",
        "company_name": "Example",
        "description": "Python",
        "url": "https://remotive.com/job/1",
    }) is None
    assert _normalize_arbeitnow({
        "title": "Sales Manager",
        "company_name": "Example",
        "description": "Manage sales",
        "url": "https://arbeitnow.com/job/1",
    }, "Europe") is None


def test_market_alias_matching():
    assert _matches_market("Amsterdam, Netherlands", "nl")
    assert _matches_market("Dubai, UAE", "ae")
    assert not _matches_market("London, United Kingdom", "de")
