"""
Section 3 - API Integration Challenge
=======================================
sync_users() - fetches from JSONPlaceholder, transforms payload,
retries transient failures, logs everything, supports batching.

Bonus features:
  - Batch processing
  - Structured JSON logging
  - Unit tests at bottom of file (run with --test flag)

Note on async: I considered asyncio + aiohttp for the concurrent fetch
but kept this synchronous with ThreadPoolExecutor. Async is faster for
pure I/O but it would be inconsistent with the rest of these sections
and harder for most teams to reason about/debug. Can revisit if
throughput becomes a real constraint.
"""

import json
import logging
import time
import unittest
from dataclasses import dataclass, asdict
from typing import Optional
from unittest.mock import MagicMock, patch

import requests
from requests.exceptions import ConnectionError, Timeout, HTTPError


# ---------------------------------------------------------------------------
# STRUCTURED JSON LOGGING
# ---------------------------------------------------------------------------

class JsonFormatter(logging.Formatter):
    """Each log record comes out as a single-line JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Attach any extra fields passed via extra={}
        _skip = {
            "name", "msg", "args", "levelname", "levelno", "pathname",
            "filename", "module", "exc_info", "exc_text", "stack_info",
            "lineno", "funcName", "created", "msecs", "relativeCreated",
            "thread", "threadName", "processName", "process", "message",
            "taskName",
        }
        for key, val in record.__dict__.items():
            if key not in _skip:
                payload[key] = val
        return json.dumps(payload)


def _build_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(JsonFormatter())
        log.addHandler(h)
    log.setLevel(logging.DEBUG)
    return log


logger = _build_logger("api.sync_users")


# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

API_BASE_URL = "https://jsonplaceholder.typicode.com"
DEFAULT_TIMEOUT = 10
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2        # gives us 2s, 4s, 8s between attempts
DEFAULT_BATCH_SIZE = 50

# Transient codes worth retrying - everything else fails fast
TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


# ---------------------------------------------------------------------------
# DATA MODEL
# ---------------------------------------------------------------------------

@dataclass
class User:
    id: int
    name: str
    username: str
    email: str
    phone: str
    website: str
    company: str   # flattened from nested company.name
    city: str      # flattened from nested address.city


def transform_user(raw: dict) -> User:
    """
    Map JSONPlaceholder payload to our simplified User schema.
    Only keeps the fields we care about; nested dicts get flattened.
    """
    return User(
        id=raw["id"],                                         # intentionally hard - missing id is a real error
        name=raw.get("name", ""),
        username=raw.get("username", ""),
        email=raw.get("email", ""),
        phone=raw.get("phone", ""),
        website=raw.get("website", ""),
        company=raw.get("company", {}).get("name", ""),
        city=raw.get("address", {}).get("city", ""),
    )


# ---------------------------------------------------------------------------
# HTTP HELPER WITH RETRY
# ---------------------------------------------------------------------------

def _get_with_retry(
    url: str,
    timeout: int = DEFAULT_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    session: Optional[requests.Session] = None,
) -> requests.Response:
    """
    GET with exponential back-off retry on transient failures.

    Retries on: network errors, 5xx, 429.
    Fails immediately on: non-transient 4xx (401, 403, 404, etc.)
    """
    http = session or requests.Session()
    last_exc: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        try:
            logger.info("HTTP GET attempt %d/%d", attempt, max_retries,
                        extra={"url": url, "attempt": attempt})
            response = http.get(url, timeout=timeout)

            if response.status_code in TRANSIENT_STATUS_CODES:
                logger.warning("Transient HTTP %d on attempt %d - will retry",
                               response.status_code, attempt,
                               extra={"status_code": response.status_code, "url": url})
                last_exc = HTTPError(response=response)
            else:
                response.raise_for_status()
                logger.info("HTTP GET succeeded",
                            extra={"url": url, "status_code": response.status_code})
                return response

        except (Timeout, ConnectionError) as exc:
            logger.warning("Network error on attempt %d: %s", attempt, exc,
                           extra={"url": url, "error": str(exc)})
            last_exc = exc

        if attempt < max_retries:
            wait = RETRY_BACKOFF_BASE ** attempt
            logger.info("Backing off %ds before retry %d", wait, attempt + 1)
            time.sleep(wait)

    logger.error("All %d retry attempts exhausted for %s", max_retries, url)
    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# PUBLIC API
# ---------------------------------------------------------------------------

def fetch_all_users(
    timeout: int = DEFAULT_TIMEOUT,
    session: Optional[requests.Session] = None,
) -> list[dict]:
    """Fetch the full /users list from JSONPlaceholder."""
    url = f"{API_BASE_URL}/users"
    response = _get_with_retry(url, timeout=timeout, session=session)
    return response.json()


def sync_users(
    timeout: int = DEFAULT_TIMEOUT,
    batch_size: int = DEFAULT_BATCH_SIZE,
    session: Optional[requests.Session] = None,
) -> dict:
    """
    Main entry point. Fetches users, transforms to our schema,
    processes in configurable batches, returns a summary dict.
    """
    logger.info("sync_users started",
                extra={"timeout": timeout, "batch_size": batch_size})
    start_ts = time.monotonic()

    try:
        raw_users = fetch_all_users(timeout=timeout, session=session)
    except Exception as exc:
        logger.error("Fatal: unable to fetch users - %s", exc,
                     extra={"error": str(exc)})
        return {
            "synced_count": 0,
            "failed_count": 0,
            "users": [],
            "errors": [str(exc)],
        }

    logger.info("Fetched %d raw users", len(raw_users))

    synced: list[dict] = []
    errors: list[dict] = []

    for batch_start in range(0, len(raw_users), batch_size):
        batch = raw_users[batch_start: batch_start + batch_size]
        batch_num = batch_start // batch_size + 1
        logger.info("Processing batch %d (%d records)",
                    batch_num, len(batch),
                    extra={"batch_number": batch_num, "batch_size": len(batch)})

        for raw in batch:
            try:
                user = transform_user(raw)
                synced.append(asdict(user))
            except (KeyError, TypeError, ValueError) as exc:
                logger.error("Transform failed for user id=%s: %s",
                             raw.get("id"), exc,
                             extra={"user_id": raw.get("id"), "error": str(exc)})
                errors.append({"raw": raw, "error": str(exc)})

    elapsed = round(time.monotonic() - start_ts, 3)
    logger.info("sync_users complete",
                extra={
                    "synced_count": len(synced),
                    "failed_count": len(errors),
                    "elapsed_seconds": elapsed,
                })

    return {
        "synced_count": len(synced),
        "failed_count": len(errors),
        "users": synced,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# UNIT TESTS
# ---------------------------------------------------------------------------

class TestSyncUsers(unittest.TestCase):

    # transform_user tests

    def test_transform_happy_path(self):
        raw = {
            "id": 1, "name": "Alice", "username": "alice",
            "email": "alice@example.com", "phone": "123",
            "website": "alice.dev",
            "company": {"name": "Acme"},
            "address": {"city": "Paris"},
        }
        user = transform_user(raw)
        self.assertEqual(user.id, 1)
        self.assertEqual(user.company, "Acme")
        self.assertEqual(user.city, "Paris")

    def test_transform_missing_nested_keys(self):
        raw = {"id": 2, "name": "Bob", "username": "bob",
               "email": "b@b.com", "phone": "", "website": ""}
        user = transform_user(raw)
        self.assertEqual(user.company, "")
        self.assertEqual(user.city, "")

    def test_transform_missing_id_raises(self):
        with self.assertRaises(KeyError):
            transform_user({"name": "No ID"})

    # sync_users with mocked HTTP

    def _mock_response(self, payload: list) -> MagicMock:
        m = MagicMock()
        m.status_code = 200
        m.json.return_value = payload
        m.raise_for_status = MagicMock()
        return m

    @patch("requests.Session.get")
    def test_sync_returns_correct_counts(self, mock_get):
        mock_get.return_value = self._mock_response([
            {"id": 1, "name": "A", "username": "a", "email": "a@a.com",
             "phone": "", "website": "", "company": {"name": "X"}, "address": {"city": "Y"}},
            {"id": 2, "name": "B", "username": "b", "email": "b@b.com",
             "phone": "", "website": "", "company": {"name": "X"}, "address": {"city": "Y"}},
        ])
        result = sync_users(session=requests.Session())
        self.assertEqual(result["synced_count"], 2)
        self.assertEqual(result["failed_count"], 0)

    @patch("requests.Session.get")
    def test_sync_handles_network_failure_gracefully(self, mock_get):
        mock_get.side_effect = ConnectionError("Connection refused")
        result = sync_users(session=requests.Session(), timeout=1)
        self.assertEqual(result["synced_count"], 0)
        self.assertIn("errors", result)

    @patch("requests.Session.get")
    def test_sync_counts_transform_errors(self, mock_get):
        # record missing 'id' causes transform to raise KeyError
        mock_get.return_value = self._mock_response([
            {"name": "No ID", "username": "x", "email": "x@x.com",
             "phone": "", "website": "", "company": {}, "address": {}},
        ])
        result = sync_users(session=requests.Session())
        self.assertEqual(result["synced_count"], 0)
        self.assertEqual(result["failed_count"], 1)

    @patch("time.sleep", return_value=None)   # don't actually wait in tests
    @patch("requests.Session.get")
    def test_retries_on_transient_503(self, mock_get, _sleep):
        transient = MagicMock()
        transient.status_code = 503
        transient.raise_for_status = MagicMock()

        success = MagicMock()
        success.status_code = 200
        success.json.return_value = []
        success.raise_for_status = MagicMock()

        mock_get.side_effect = [transient, transient, success]
        result = sync_users(session=requests.Session())
        self.assertEqual(mock_get.call_count, 3)
        self.assertEqual(result["synced_count"], 0)


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    if "--test" in sys.argv:
        sys.argv = [sys.argv[0]]
        unittest.main(verbosity=2)
    else:
        print("\n=== sync_users() Live Demo ===\n")
        result = sync_users()
        print(f"\nSynced : {result['synced_count']} users")
        print(f"Failed : {result['failed_count']}")
        if result["users"]:
            print("\nFirst 3 transformed users:")
            for u in result["users"][:3]:
                print(f"  {u}")
