import pytest

from src.tools.jsearch_client import _extract_raw_jobs


def test_extract_jobs_from_search_v2_object_payload():
    jobs = [{"job_title": "AI Engineer"}]
    extracted, cursor = _extract_raw_jobs({
        "status": "OK",
        "data": {"jobs": jobs, "cursor": "next-page"},
    })

    assert extracted == jobs
    assert cursor == "next-page"


def test_extract_jobs_from_list_payload():
    jobs = [{"job_title": "Python Developer"}]
    extracted, cursor = _extract_raw_jobs({
        "status": "OK",
        "data": jobs,
    })

    assert extracted == jobs
    assert cursor is None


def test_extract_jobs_from_empty_v2_payload():
    extracted, cursor = _extract_raw_jobs({
        "status": "OK",
        "data": {"jobs": [], "cursor": None},
    })

    assert extracted == []
    assert cursor is None


def test_rejects_jsearch_error_payload():
    with pytest.raises(ValueError, match="JSearch API error"):
        _extract_raw_jobs({
            "status": "ERROR",
            "error": {"message": "quota exceeded"},
        })


def test_rejects_unknown_data_shape():
    with pytest.raises(ValueError, match="Unexpected JSearch data shape"):
        _extract_raw_jobs({"status": "OK", "data": "unexpected"})
