import os
import requests
from datetime import datetime
from typing import Optional

from src.memory.profile import ProfileManager

JSEARCH_HOST = "jsearch.p.rapidapi.com"
JSEARCH_URL = f"https://{JSEARCH_HOST}/search-v2"

MONTHLY_CALL_CAP = 200
SAFETY_MARGIN = 20

PRIORITY_ROLES = [
    "AI Automation Engineer",
    "AI Agent Developer",
    "AI Engineer",
    "Python Backend Engineer",
    "Backend Developer",
    "Full Stack Developer",
]

PUBLISHER_PLATFORM_MAP = {
    "naukri": "naukri",
    "wellfound": "wellfound",
    "angellist": "wellfound",
    "indeed": "indeed",
    "linkedin": "linkedin",
    "glassdoor": "glassdoor",
    "ziprecruiter": "ziprecruiter",
    "monster": "monster",
}
AUTO_APPLY_PLATFORMS = {"naukri", "wellfound"}


def build_combined_query(location: str = "") -> str:
    """Build a role-focused query; country targeting is passed separately."""
    roles_clause = " OR ".join(PRIORITY_ROLES)
    return f"{roles_clause} {location}".strip()


def detect_platform_from_publisher(publisher: str) -> str:
    publisher_lower = (publisher or "").lower()
    for key, platform in PUBLISHER_PLATFORM_MAP.items():
        if key in publisher_lower:
            return platform
    return "web"


def _usage_key_for_month() -> str:
    return f"jsearch_calls_{datetime.utcnow().strftime('%Y_%m')}"


def _get_call_count(p: ProfileManager) -> int:
    raw = p.get(_usage_key_for_month())
    try:
        return int(raw) if raw else 0
    except (TypeError, ValueError):
        return 0


def _increment_call_count(p: ProfileManager) -> int:
    count = _get_call_count(p) + 1
    p.set(_usage_key_for_month(), str(count), "system")
    return count


def get_usage() -> dict:
    p = ProfileManager()
    used = _get_call_count(p)
    return {"used": used, "cap": MONTHLY_CALL_CAP, "remaining": max(0, MONTHLY_CALL_CAP - used)}


def _extract_raw_jobs(payload: dict) -> tuple[list, Optional[str]]:
    """Accept both documented JSearch response envelopes.

    /search-v2 commonly returns data={jobs: [...], cursor: ...}; some
    responses/versions return data=[...]. Reject unknown shapes instead
    of silently reporting a successful zero-result scan.
    """
    if not isinstance(payload, dict):
        raise ValueError("JSearch response must be a JSON object")

    if str(payload.get("status", "")).upper() == "ERROR":
        error = payload.get("error") or {}
        raise ValueError(f"JSearch API error: {error.get('message') or error}")

    data = payload.get("data")
    if isinstance(data, dict):
        jobs = data.get("jobs")
        cursor = data.get("cursor")
    elif isinstance(data, list):
        jobs = data
        cursor = payload.get("cursor")
    else:
        raise ValueError(f"Unexpected JSearch data shape: {type(data).__name__}")

    if jobs is None:
        jobs = []
    if not isinstance(jobs, list):
        raise ValueError("JSearch jobs field is not a list")
    return jobs, cursor


def search_jobs(query: str, num_pages: int = 1, date_posted: str = "all", country: str = "in") -> Optional[list]:
    """Fetch and normalize jobs from JSearch. Returns None on configuration,
    quota, HTTP, API, or response-shape errors; an empty list means a valid
    response contained no jobs.
    """
    api_key = os.getenv("RAPIDAPI_KEY")
    if not api_key:
        print("[JSearch] RAPIDAPI_KEY not set — skipping live job search.")
        return None

    p = ProfileManager()
    used = _get_call_count(p)
    if used >= MONTHLY_CALL_CAP - SAFETY_MARGIN:
        print(f"[JSearch] Quota guard tripped ({used}/{MONTHLY_CALL_CAP}) — skipping call.")
        return None

    headers = {
        "x-rapidapi-key": api_key,
        "x-rapidapi-host": JSEARCH_HOST,
        "Content-Type": "application/json",
    }
    params = {
        "query": query,
        "num_pages": str(num_pages),
        "date_posted": date_posted,
        "country": country,
    }

    try:
        resp = requests.get(JSEARCH_URL, headers=headers, params=params, timeout=15)
        _increment_call_count(p)

        if resp.status_code == 429:
            print("[JSearch] 429 — RapidAPI reports quota exceeded.")
            return None
        if resp.status_code != 200:
            print(f"[JSearch] Unexpected status {resp.status_code}: {resp.text[:300]}")
            return None

        payload = resp.json()
        raw_jobs, next_cursor = _extract_raw_jobs(payload)
        print(
            f"[JSearch] {len(raw_jobs)} raw jobs returned "
            f"| cursor present: {next_cursor is not None}"
        )

        normalized = []
        skipped = 0
        for job in raw_jobs:
            if not isinstance(job, dict):
                skipped += 1
                continue

            url = job.get("job_apply_link") or job.get("job_google_link") or ""
            title = (job.get("job_title") or "").strip()
            company = (job.get("employer_name") or "").strip()
            description = (job.get("job_description") or "").strip()

            if not url or not title or not company:
                skipped += 1
                continue

            platform = detect_platform_from_publisher(job.get("job_publisher", ""))
            city = (job.get("job_city") or "").strip()
            state = (job.get("job_state") or "").strip()
            country_name = (job.get("job_country") or "").strip()
            location = ", ".join(part for part in (city, state, country_name) if part)
            normalized.append({
                "title": title,
                "company": company,
                "description": description[:4000],
                "snippet": description[:200],
                "location": location,
                "is_remote": job.get("job_is_remote") is True or str(job.get("job_is_remote", "")).lower() == "true",
                "url": url,
                "platform": platform,
                "auto_apply": platform in AUTO_APPLY_PLATFORMS,
            })

        print(f"[JSearch] {len(normalized)} normalized jobs | skipped {skipped} incomplete records.")
        return normalized

    except Exception as e:
        print(f"[JSearch] Request/response failed: {e}")
        return None
