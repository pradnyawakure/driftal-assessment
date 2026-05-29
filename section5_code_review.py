"""
Section 5 - Code Review Exercise
==================================
Original code under review:

    import requests

    def get_user(id):
        response = requests.get(
            f"https://api.company.com/users/{id}"
        )
        return response.json()

    for i in range(10000):
        user = get_user(i)
        print(user["name"])

10 findings, ranked CRITICAL -> LOW.
Each one has: what it is, why it matters, and the fix.
"""

# ==============================================================
# CODE REVIEW FINDINGS
# ==============================================================

REVIEW = """
=============================================================
  Code Review: get_user() / bulk fetch loop
  Severity: CRITICAL | HIGH | MEDIUM | LOW
=============================================================

FINDING 1 - CRITICAL | No error handling on the HTTP response
-------------------------------------------------------------
Code   : response.json()  (no status check before this)
Risk   : Any non-200 response calls .json() on an error body.
         If the server sends back HTML on a 503 (common with
         gateway errors), .json() raises JSONDecodeError and
         the entire loop dies having processed zero records.
         Worse: if the server returns a JSON error body on a
         500, you get an error dict back and user["name"] raises
         KeyError silently in the middle of valid data.
Fix    : Call response.raise_for_status() before .json().
         Wrap in try/except so one failure doesn't kill all 10k.


FINDING 2 - CRITICAL | No timeout on the request
-------------------------------------------------------------
Code   : requests.get(url)   <- no timeout parameter
Risk   : If the server hangs, the process waits forever. This
         isn't hypothetical - any network blip or slow server
         holds a thread indefinitely. In production that means
         thread pool starvation or just a job that never finishes.
Fix    : Always pass timeout=(connect_s, read_s), e.g. (5, 30).


FINDING 3 - HIGH | 10,000 sequential HTTP requests (N+1)
-------------------------------------------------------------
Code   : for i in range(10000): get_user(i)
Risk   : At 200ms average latency that loop takes ~33 minutes.
         Every request also opens and closes a TCP connection
         because there's no Session - no keep-alive, each call
         re-does the TCP handshake. And you'll almost certainly
         hit whatever rate limit the API has.
Fix    : (a) Check if the API supports bulk fetch
             (/users?ids=1,2,3...)
         (b) Use ThreadPoolExecutor for concurrent requests
             with a sensible max_workers cap (e.g. 20)
         (c) At minimum: reuse a requests.Session() for TCP
             keep-alive across all 10k calls


FINDING 4 - HIGH | URL injection via `id`
-------------------------------------------------------------
Code   : f"https://api.company.com/users/{id}"
Risk   : If `id` ever comes from user input rather than
         range(), a value like "../../admin" or "1?admin=true"
         can manipulate the URL. Even with integer IDs from
         range() right now, nothing validates the input type.
Fix    : Validate that id is a non-negative int. For string
         IDs, url-encode with urllib.parse.quote(str(id), safe='')


FINDING 5 - HIGH | KeyError crash on user["name"]
-------------------------------------------------------------
Code   : print(user["name"])
Risk   : If any of 10,000 records is missing "name" (deleted
         user, schema change, partial response), KeyError
         terminates the whole loop. Everything after that record
         gets silently skipped.
Fix    : user.get("name", "<unknown>") or proper schema
         validation before the print.


FINDING 6 - MEDIUM | Hardcoded production URL
-------------------------------------------------------------
Code   : "https://api.company.com/users/{id}"
Risk   : You can't point this at staging/dev without editing
         code. Any fork immediately hits production. The URL
         may also contain environment-specific routing info
         that shouldn't live in source control.
Fix    : BASE_URL = os.environ.get("USERS_API_BASE_URL", "...")


FINDING 7 - MEDIUM | No retry on transient failures
-------------------------------------------------------------
Code   : Single requests.get() with no retry logic
Risk   : At 10,000 requests the probability of hitting at
         least one transient 503 or network blip is basically
         100% in a real environment. One failure dumps the whole
         batch.
Fix    : urllib3.Retry + HTTPAdapter, or tenacity decorator.


FINDING 8 - MEDIUM | No logging or observability
-------------------------------------------------------------
Code   : Only print() calls, nothing structured
Risk   : No audit trail of how many records were fetched, which
         IDs failed, how long it ran, or what went wrong. When
         this fails in production you're re-running the job blind.
Fix    : Structured logging with counters. Log start, each
         failure with the user_id, and a final summary line.


FINDING 9 - LOW | `id` shadows Python built-in
-------------------------------------------------------------
Code   : def get_user(id):
Risk   : Shadows id(). Not a runtime failure but it confuses
         static analysis tools and other developers, and Pylint
         will flag it. Minor but worth fixing.
Fix    : Rename to user_id or record_id.


FINDING 10 - LOW | No type hints
-------------------------------------------------------------
Code   : def get_user(id):
Risk   : Callers don't know the expected type of id or what
         comes back. Mypy can't help catch misuse.
Fix    : def get_user(user_id: int) -> Optional[dict]:
"""


# ==============================================================
# CORRECTED IMPLEMENTATION
# ==============================================================

import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger("api.users")

BASE_URL = os.environ.get("USERS_API_BASE_URL", "https://api.company.com")
REQUEST_TIMEOUT = (5, 30)    # (connect, read) in seconds
MAX_WORKERS = 20             # concurrent threads for bulk fetch


def _build_session(max_retries: int = 3, backoff_factor: float = 0.5) -> requests.Session:
    """
    Session with connection pooling and automatic retry on transient failures.
    """
    retry = Retry(
        total=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def get_user(
    user_id: int,
    session: Optional[requests.Session] = None,
) -> Optional[dict]:
    """
    Fetch a single user by ID.
    Returns the user dict, or None on any error.
    Doesn't raise - errors are logged so a bad record doesn't stop the batch.
    """
    if not isinstance(user_id, int) or user_id < 0:
        logger.error("Invalid user_id: %r", user_id)
        return None

    url = f"{BASE_URL}/users/{user_id}"
    http = session or requests.Session()

    try:
        response = http.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as exc:
        logger.error("HTTP %d for user_id=%d: %s",
                     exc.response.status_code, user_id, exc)
    except requests.Timeout:
        logger.error("Timeout fetching user_id=%d", user_id)
    except requests.ConnectionError as exc:
        logger.error("Connection error for user_id=%d: %s", user_id, exc)
    except ValueError as exc:
        logger.error("Invalid JSON for user_id=%d: %s", user_id, exc)
    return None


def get_users_bulk(
    user_ids: list[int],
    max_workers: int = MAX_WORKERS,
) -> list[dict]:
    """
    Fetch a list of users concurrently.
    Returns only successful records; failed ones are logged.
    """
    session = _build_session()
    results: list[dict] = []

    logger.info("Fetching %d users with %d workers", len(user_ids), max_workers)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_id = {
            pool.submit(get_user, uid, session): uid
            for uid in user_ids
        }
        for future in as_completed(future_to_id):
            uid = future_to_id[future]
            try:
                user = future.result()
                if user:
                    name = user.get("name", "<unknown>")
                    logger.debug("Fetched user_id=%d name=%s", uid, name)
                    results.append(user)
            except Exception as exc:
                logger.error("Unexpected error for user_id=%d: %s", uid, exc)

    logger.info("Bulk fetch complete: %d/%d succeeded", len(results), len(user_ids))
    return results


if __name__ == "__main__":
    print(REVIEW)

    logging.basicConfig(level=logging.INFO)
    print("\n=== Corrected bulk fetch (10 users as demo) ===\n")
    users = get_users_bulk(list(range(1, 11)))
    for u in users:
        print(f"  {u.get('name', '<unknown>')}")
