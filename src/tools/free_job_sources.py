"""Keyless job feeds: Arbeitnow (Europe/UK) and Remotive (remote)."""
from __future__ import annotations

import re
from html import unescape
from typing import Any

import requests

ARBEITNOW_EU_URL = "https://www.arbeitnow.com/api/job-board-api"
ARBEITNOW_UK_URL = "https://www.arbeitnow.co.uk/api/job-board-api"
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
REQUEST_TIMEOUT = 20
MAX_ARBEITNOW_PAGES = 3

PRIORITY_TERMS = (
    "ai", "artificial intelligence", "machine learning", "llm",
    "automation", "agent", "python", "backend", "back-end",
    "full stack", "software engineer", "software developer",
    "api developer", "fastapi",
)
MARKETS = {
    "de": "Germany", "nl": "Netherlands", "gb": "United Kingdom",
    "ae": "United Arab Emirates", "sg": "Singapore", "in": "India",
}
MARKET_ALIASES = {
    "de": ("germany", "deutschland", "berlin", "munich", "münchen", "hamburg", "frankfurt", "cologne", "köln"),
    "nl": ("netherlands", "the netherlands", "holland", "amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague"),
    "gb": ("united kingdom", "uk", "england", "scotland", "wales", "london", "manchester", "birmingham", "bristol", "edinburgh", "glasgow"),
    "ae": ("united arab emirates", "uae", "dubai", "abu dhabi", "sharjah"),
    "sg": ("singapore",),
    "in": ("india", "bengaluru", "bangalore", "mumbai", "pune", "hyderabad", "chennai", "delhi", "gurugram", "gurgaon", "kochi"),
}


def _clean_text(value: Any) -> str:
    text = unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _is_target_role(title: str, description: str) -> bool:
    haystack = f"{title} {description}".lower()
    return any(re.search(r"\\b" + re.escape(term) + r"\\b", haystack) for term in PRIORITY_TERMS)


def _is_entry_level(title: str, description: str) -> bool:
    if re.search(r"\b(senior|staff|principal|lead|manager|director|head of|vp)\b", title, re.I):
        return False
    years = re.findall(r"(\d+)\s*\+?\s*years?\s+(?:of\s+)?(?:experience|exp)", description, re.I)
    return not any(int(value) >= 2 for value in years)


def _normalize_arbeitnow(job: dict, source_market: str) -> dict | None:
    title = _clean_text(job.get("title"))
    company = _clean_text(job.get("company_name"))
    description = _clean_text(job.get("description"))
    url = str(job.get("url") or "").strip()
    if not title or not company or not url or not _is_target_role(title, description):
        return None
    if not _is_entry_level(title, description):
        return None
    return {
        "title": title, "company": company, "description": description[:4000],
        "snippet": description[:200], "location": _clean_text(job.get("location")) or source_market,
        "is_remote": job.get("remote") is True or str(job.get("remote", "")).lower() == "true",
        "url": url, "platform": "arbeitnow", "auto_apply": False, "source_market": source_market,
    }


def _normalize_remotive(job: dict) -> dict | None:
    title = _clean_text(job.get("title"))
    company = _clean_text(job.get("company_name"))
    description = _clean_text(job.get("description"))
    url = str(job.get("url") or "").strip()
    if not title or not company or not url or not _is_target_role(title, description):
        return None
    if not _is_entry_level(title, description):
        return None
    return {
        "title": title, "company": company, "description": description[:4000],
        "snippet": description[:200],
        "location": _clean_text(job.get("candidate_required_location")) or "Remote",
        "is_remote": True, "url": url, "platform": "remotive",
        "auto_apply": False, "source_market": "Remote",
    }


def _extract_arbeitnow_jobs(payload: Any) -> tuple[list[dict], str | None]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Unexpected Arbeitnow response: expected an object with a data list")
    return payload["data"], (payload.get("links") or {}).get("next")


def _extract_remotive_jobs(payload: Any) -> list[dict]:
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("Unexpected Remotive response: expected an object with a jobs list")
    return payload["jobs"]


def _fetch_paginated_arbeitnow(session: requests.Session, url: str) -> list[dict]:
    jobs: list[dict] = []
    next_url: str | None = url
    pages = 0
    while next_url and pages < MAX_ARBEITNOW_PAGES:
        response = session.get(next_url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        page_jobs, next_url = _extract_arbeitnow_jobs(response.json())
        jobs.extend(page_jobs)
        pages += 1
    return jobs


def _matches_market(location: str, country_code: str) -> bool:
    normalized = (location or "").lower()
    return any(alias in normalized for alias in MARKET_ALIASES[country_code])


def fetch_jobs_by_market(markets: list[tuple[str, str]] | None = None) -> dict[str, list[dict]]:
    """Fetch providers once; isolate partial outages and fail only if all are down."""
    markets = markets or list(MARKETS.items())
    result = {code: [] for code, _ in markets}
    errors: list[str] = []
    session = requests.Session()
    session.headers.update({"User-Agent": "DOOM-job-scanner/1.0"})

    try:
        eu_jobs = _fetch_paginated_arbeitnow(session, ARBEITNOW_EU_URL)
        for raw in eu_jobs:
            normalized = _normalize_arbeitnow(raw, "Europe")
            if normalized:
                for code, _ in markets:
                    if code in ("de", "nl") and _matches_market(normalized["location"], code):
                        result[code].append(normalized)
        uk_jobs = _fetch_paginated_arbeitnow(session, ARBEITNOW_UK_URL)
        for raw in uk_jobs:
            normalized = _normalize_arbeitnow(raw, "United Kingdom")
            if normalized and "gb" in result:
                result["gb"].append(normalized)
    except Exception as exc:
        errors.append(f"Arbeitnow: {exc}")

    try:
        response = session.get(REMOTIVE_URL, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        for raw in _extract_remotive_jobs(response.json()):
            normalized = _normalize_remotive(raw)
            if not normalized:
                continue
            candidate_location = normalized["location"].lower()
            worldwide = any(token in candidate_location for token in ("worldwide", "anywhere", "global"))
            for code, market_name in markets:
                if worldwide or _matches_market(candidate_location, code):
                    result[code].append({**normalized, "source_market": market_name})
    except Exception as exc:
        errors.append(f"Remotive: {exc}")
    finally:
        session.close()

    if len(errors) == 2:
        raise RuntimeError("All free job providers failed: " + " | ".join(errors))
    for code, jobs in result.items():
        unique, seen = [], set()
        for job in jobs:
            key = job["url"].rstrip("/")
            if key not in seen:
                seen.add(key)
                unique.append(job)
        result[code] = unique
        print(f"[FreeJobs] {MARKETS.get(code, code)}: {len(unique)} jobs.")
    for error in errors:
        print(f"[FreeJobs] WARNING: {error}")
    return result
