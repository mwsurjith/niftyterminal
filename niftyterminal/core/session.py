"""
Core session management for NSE India API requests.

This module provides the core fetch function that handles:
- Session creation with cookie warmup
- Session reuse for batch operations
- Browser-like headers to avoid anti-bot detection
- Robust error handling for network and JSON failures
"""

import time
import asyncio
import random
import httpx
from typing import Optional, Union, List, Any

# User-Agent rotation pool — realistic browser strings across Chrome/Firefox/Safari
_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
]


def _random_ua() -> str:
    return random.choice(_USER_AGENTS)


# Browser-like headers to mimic real browser requests
HEADERS = {
    "User-Agent": _random_ua(),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "X-Requested-With": "XMLHttpRequest",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}


class _SyncRateLimiter:
    """Enforces a max requests-per-second rate with jitter."""

    def __init__(self, max_rps: float = 3.0):
        self.min_interval = 1.0 / max_rps
        self._last: float = 0.0

    def wait(self):
        elapsed = time.monotonic() - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed + random.uniform(0, 0.05))
        self._last = time.monotonic()


class _AsyncRateLimiter:
    """Async version of the rate limiter."""

    def __init__(self, max_rps: float = 3.0):
        self.min_interval = 1.0 / max_rps
        self._last: float = 0.0
        self._lock: Optional[asyncio.Lock] = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def wait(self):
        async with self._get_lock():
            loop = asyncio.get_event_loop()
            elapsed = loop.time() - self._last
            if elapsed < self.min_interval:
                await asyncio.sleep(self.min_interval - elapsed + random.uniform(0, 0.05))
            self._last = loop.time()


# Module-level rate limiters (3 req/s, matching NSE's enforced limit)
_sync_limiter = _SyncRateLimiter(max_rps=3.0)
_async_limiter = _AsyncRateLimiter(max_rps=3.0)

# NSE URLs for session warmup
NSE_BASE_URL = "https://www.nseindia.com"
NSE_HOMEPAGE = NSE_BASE_URL
NSE_OPTION_CHAIN = f"{NSE_BASE_URL}/option-chain"

# Warmup delay settings (reduced for speed)
WARMUP_DELAY_MIN = 0.1
WARMUP_DELAY_MAX = 0.2


def _create_session(is_async: bool = False) -> Union[httpx.Client, httpx.AsyncClient]:
    """
    Create a new httpx session with browser-like headers and a fresh random User-Agent.
    """
    headers = {**HEADERS, "User-Agent": _random_ua()}
    if is_async:
        return httpx.AsyncClient(headers=headers, follow_redirects=True)
    return httpx.Client(headers=headers, follow_redirects=True)


async def _awarmup_session(session: httpx.AsyncClient, timeout: int = 10, fast: bool = False) -> bool:
    """
    Asynchronously warm up the session by visiting NSE homepage.
    """
    warmup_headers = {
        **HEADERS,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Cache-Control": "max-age=0",
    }
    
    try:
        response = await session.get(
            NSE_HOMEPAGE, 
            headers=warmup_headers,
            timeout=timeout
        )
        response.raise_for_status()
        
        if fast:
            await asyncio.sleep(random.uniform(WARMUP_DELAY_MIN, WARMUP_DELAY_MAX))
        else:
            await asyncio.sleep(random.uniform(0.3, 0.5))
        
        return True
    except httpx.HTTPError:
        return False


def _warmup_session(session: httpx.Client, timeout: int = 10, fast: bool = False) -> bool:
    """
    Synchronously warm up the session by visiting NSE homepage.
    """
    warmup_headers = {
        **HEADERS,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Cache-Control": "max-age=0",
    }
    
    try:
        response = session.get(
            NSE_HOMEPAGE, 
            headers=warmup_headers,
            timeout=timeout
        )
        response.raise_for_status()
        
        if fast:
            time.sleep(random.uniform(WARMUP_DELAY_MIN, WARMUP_DELAY_MAX))
        else:
            time.sleep(random.uniform(0.3, 0.5))
        
        return True
    except httpx.HTTPError:
        return False


async def _afetch_with_session(session: httpx.AsyncClient, url: str, timeout: int = 10, params: Optional[dict] = None) -> dict:
    """
    Asynchronously fetch data using an existing session.
    """
    try:
        response = await session.get(
            url, 
            timeout=timeout, 
            params=params,
            headers={"Referer": NSE_OPTION_CHAIN}
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        return {}


def _fetch_with_session(session: httpx.Client, url: str, timeout: int = 10, params: Optional[dict] = None) -> dict:
    """
    Synchronously fetch data using an existing session.
    """
    try:
        response = session.get(
            url, 
            timeout=timeout, 
            params=params,
            headers={"Referer": NSE_OPTION_CHAIN}
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        return {}


class AsyncNSESession:
    """
    An asynchronous NSE session manager. 
    By default, uses the shared global client for maximum performance.
    """
    
    def __init__(self, timeout: int = 10, use_shared: bool = True):
        self.timeout = timeout
        self.session = None
        self.use_shared = use_shared
        self._warmed_up = False
    
    async def __aenter__(self):
        if self.use_shared:
            self.session = await get_shared_client(self.timeout)
            self._warmed_up = True # Shared client is already warmed up
        else:
            self.session = _create_session(is_async=True)
            self._warmed_up = await _awarmup_session(self.session, timeout=self.timeout, fast=True)
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session and not self.use_shared:
            await self.session.aclose()
        return False
    
    async def fetch(self, url: str, params: Optional[dict] = None, retries: int = 1) -> dict:
        """Fetch data using the session with rate limiting and explicit 401 handling."""
        if not self._warmed_up:
            if self.use_shared:
                self.session = await get_shared_client(self.timeout)
                self._warmed_up = True
            else:
                self._warmed_up = await _awarmup_session(self.session, timeout=self.timeout, fast=True)

        for attempt in range(retries + 1):
            try:
                await _async_limiter.wait()
                response = await self.session.get(
                    url,
                    timeout=self.timeout,
                    params=params,
                    headers={"Referer": NSE_OPTION_CHAIN}
                )

                if response.status_code == 401:
                    # Stale cookies — refresh and retry
                    if attempt < retries:
                        if self.use_shared:
                            await refresh_shared_client(self.timeout)
                            self.session = await get_shared_client(self.timeout)
                        else:
                            await _awarmup_session(self.session, timeout=self.timeout, fast=True)
                    continue

                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError:
                        pass

                if attempt < retries:
                    if self.use_shared:
                        await refresh_shared_client(self.timeout)
                        self.session = await get_shared_client(self.timeout)
                    else:
                        await _awarmup_session(self.session, timeout=self.timeout, fast=True)
                    await asyncio.sleep(random.uniform(0.2, 0.4))
            except Exception:
                if attempt < retries:
                    if self.use_shared:
                        await refresh_shared_client(self.timeout)
                        self.session = await get_shared_client(self.timeout)
                    else:
                        await _awarmup_session(self.session, timeout=self.timeout, fast=True)
                    await asyncio.sleep(random.uniform(0.2, 0.4))

        return {}


class NSESession:
    """
    A reusable synchronous NSE session for batch operations.
    """
    
    def __init__(self, timeout: int = 10):
        self.timeout = timeout
        self.session = None
        self._warmed_up = False
    
    def __enter__(self):
        self.session = _create_session(is_async=False)
        self._warmed_up = _warmup_session(self.session, timeout=self.timeout, fast=True)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            self.session.close()
        return False
    
    def fetch(self, url: str, params: Optional[dict] = None, retries: int = 1) -> dict:
        """Fetch data using the reusable sync session."""
        if not self._warmed_up:
            self._warmed_up = _warmup_session(self.session, timeout=self.timeout, fast=True)
        
        for attempt in range(retries + 1):
            result = _fetch_with_session(self.session, url, self.timeout, params)
            if result:
                return result
            
            if attempt < retries:
                time.sleep(random.uniform(0.2, 0.4))
                self._warmed_up = _warmup_session(self.session, timeout=self.timeout, fast=True)
        
        return {}


# Shared session instance
_SHARED_ASYNC_CLIENT: Optional[httpx.AsyncClient] = None
_LAST_WARMUP_TIME: float = 0
_SESSION_LOCK = asyncio.Lock()

async def get_shared_client(timeout: int = 10) -> httpx.AsyncClient:
    """
    Get or create a shared httpx.AsyncClient with automatic warmup.
    Refreshes session if older than 10 minutes.
    """
    global _SHARED_ASYNC_CLIENT, _LAST_WARMUP_TIME
    
    async with _SESSION_LOCK:
        now = time.time()
        # Refresh if client doesn't exist or is older than 10 minutes (600 seconds)
        if _SHARED_ASYNC_CLIENT is None or (now - _LAST_WARMUP_TIME) > 600:
            if _SHARED_ASYNC_CLIENT:
                try:
                    await _SHARED_ASYNC_CLIENT.aclose()
                except Exception:
                    pass
            
            _SHARED_ASYNC_CLIENT = httpx.AsyncClient(
                headers={**HEADERS, "User-Agent": _random_ua()},
                follow_redirects=True,
                timeout=timeout
            )
            await _awarmup_session(_SHARED_ASYNC_CLIENT, timeout=timeout, fast=True)
            _LAST_WARMUP_TIME = now
            
        return _SHARED_ASYNC_CLIENT

async def refresh_shared_client(timeout: int = 10):
    """Force a session refresh."""
    global _SHARED_ASYNC_CLIENT, _LAST_WARMUP_TIME
    async with _SESSION_LOCK:
        if _SHARED_ASYNC_CLIENT:
            try:
                await _SHARED_ASYNC_CLIENT.aclose()
            except Exception:
                pass
        _SHARED_ASYNC_CLIENT = None
        _LAST_WARMUP_TIME = 0
    return await get_shared_client(timeout)

async def afetch(url: str, timeout: int = 10, params: Optional[dict] = None, retries: int = 2) -> dict:
    """
    Asynchronously fetch data from an NSE API endpoint using a shared session.
    Automatically handles session refresh on failure and enforces rate limiting.
    """
    for attempt in range(retries + 1):
        try:
            await _async_limiter.wait()
            session = await get_shared_client(timeout)
            response = await session.get(
                url,
                params=params,
                timeout=timeout,
                headers={"Referer": NSE_OPTION_CHAIN}
            )

            if response.status_code == 401:
                # Stale cookies — always refresh on 401
                if attempt < retries:
                    await refresh_shared_client(timeout)
                continue

            # NSE sometimes returns 200 but with empty or invalid content if cookies are stale
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    # Stale session or blocked
                    pass

            # Any other non-200 status → refresh and retry
            if attempt < retries:
                await refresh_shared_client(timeout)
                await asyncio.sleep(random.uniform(0.3, 0.5))

        except (httpx.HTTPError, Exception):
            if attempt < retries:
                await refresh_shared_client(timeout)
                await asyncio.sleep(random.uniform(0.3, 0.5))

    return {}


def fetch(url: str, timeout: int = 10, params: Optional[dict] = None, retries: int = 2) -> dict:
    """
    Synchronously fetch data from an NSE API endpoint with session warmup and rate limiting.
    """
    for attempt in range(retries + 1):
        with _create_session(is_async=False) as session:
            try:
                if not _warmup_session(session, timeout=timeout, fast=True):
                    if attempt < retries:
                        time.sleep(random.uniform(0.3, 0.5))
                        continue

                _sync_limiter.wait()
                response = session.get(
                    url,
                    params=params,
                    timeout=timeout,
                    headers={"Referer": NSE_OPTION_CHAIN}
                )

                if response.status_code == 401:
                    # Stale cookies — next iteration will create a fresh session
                    if attempt < retries:
                        time.sleep(random.uniform(0.3, 0.5))
                    continue

                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError):
                if attempt < retries:
                    time.sleep(random.uniform(0.3, 0.5))
    return {}


async def afetch_raw(url: str, timeout: int = 10, retries: int = 2) -> str:
    """
    Asynchronously fetch raw text content from a URL.
    """
    headers = {**HEADERS, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    for attempt in range(retries + 1):
        async with httpx.AsyncClient(headers=headers, follow_redirects=True) as session:
            try:
                response = await session.get(url, timeout=timeout)
                response.raise_for_status()
                return response.text
            except httpx.HTTPError:
                if attempt < retries:
                    await asyncio.sleep(random.uniform(0.3, 0.5))
    return ""


def fetch_raw(url: str, timeout: int = 10, retries: int = 2) -> str:
    """
    Synchronously fetch raw text content from a URL.
    """
    headers = {**HEADERS, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    for attempt in range(retries + 1):
        with httpx.Client(headers=headers, follow_redirects=True) as session:
            try:
                response = session.get(url, timeout=timeout)
                response.raise_for_status()
                return response.text
            except httpx.HTTPError:
                if attempt < retries:
                    time.sleep(random.uniform(0.3, 0.5))
    return ""


# Nifty Indices API configuration (niftyindices.com)
NIFTY_INDICES_HEADERS = {
    'Connection': 'keep-alive',
    'sec-ch-ua': '" Not;A Brand";v="99", "Google Chrome";v="91", "Chromium";v="91"',
    'Accept': 'application/json, text/javascript, */*; q=0.01',
    'DNT': '1',
    'X-Requested-With': 'XMLHttpRequest',
    'sec-ch-ua-mobile': '?0',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Content-Type': 'application/json; charset=UTF-8',
    'Origin': 'https://niftyindices.com',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Dest': 'empty',
    'Referer': 'https://niftyindices.com/reports/historical-data',
    'Accept-Language': 'en-US,en;q=0.9,hi;q=0.8',
}

# Nifty Indices API endpoints
# The site migrated from ASP.NET WebMethods (/Backpage.aspx/<method>, responses
# wrapped in {"d": "..."}) to MVC routes (/BackPage/<method>, bare JSON arrays)
# around July 2026. The old .aspx routes now 302-redirect to a login page.
NIFTY_INDEX_HISTORY_URL = "https://niftyindices.com/BackPage/getHistoricaldatatabletoString"
NIFTY_INDEX_PE_PB_DIV_URL = "https://niftyindices.com/BackPage/getpepbHistoricaldataDBtoString"
NIFTY_INDEX_TOTAL_RETURNS_URL = "https://niftyindices.com/BackPage/getTotalReturnIndexString"


# Shared NiftyIndices session instance
_SHARED_NIFTY_INDICES_CLIENT: Optional[httpx.AsyncClient] = None
_NIFTY_INDICES_LOCK = asyncio.Lock()

async def get_shared_nifty_indices_client(timeout: int = 30) -> httpx.AsyncClient:
    """Get or create a shared client for Nifty Indices."""
    global _SHARED_NIFTY_INDICES_CLIENT
    async with _NIFTY_INDICES_LOCK:
        if _SHARED_NIFTY_INDICES_CLIENT is None:
            _SHARED_NIFTY_INDICES_CLIENT = httpx.AsyncClient(
                headers=NIFTY_INDICES_HEADERS, 
                timeout=timeout
            )
        return _SHARED_NIFTY_INDICES_CLIENT

class NiftyIndicesSession:
    """
    Session for fetching data from Nifty Indices (niftyindices.com).
    """
    
    def __init__(self, timeout: int = 30, use_shared: bool = True):
        self.timeout = timeout
        self.session = None
        self.asession = None
        self.use_shared = use_shared

    def __enter__(self):
        self.session = httpx.Client(headers=NIFTY_INDICES_HEADERS, timeout=self.timeout)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            self.session.close()
        return False

    async def __aenter__(self):
        if self.use_shared:
            self.asession = await get_shared_nifty_indices_client(self.timeout)
        else:
            self.asession = httpx.AsyncClient(headers=NIFTY_INDICES_HEADERS, timeout=self.timeout)
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.asession and not self.use_shared:
            await self.asession.aclose()
        return False
    
    def _build_cinfo(self, index_symbol: str, start_date: str, end_date: str) -> dict:
        cinfo = f"{{'name':'{index_symbol}','startDate':'{start_date}','endDate':'{end_date}','indexName':'{index_symbol}'}}"
        return {"cinfo": cinfo}
    
    @staticmethod
    def _parse_response(response, url: str) -> list:
        """Parse a Nifty Indices API response into a list of records.

        Handles both the current MVC shape (bare JSON array, sometimes
        double-encoded as a JSON string) and the legacy WebMethod shape
        ({"d": "<json string>"}). Warns instead of silently returning []
        so callers can tell 'no rows' from 'request failed'.
        """
        import json
        import sys

        if response.status_code != 200:
            print(
                f"niftyterminal: {url} returned HTTP {response.status_code}",
                file=sys.stderr,
            )
            return []
        try:
            result = response.json()
            if isinstance(result, dict):
                result = json.loads(result.get("d", "[]"))
            if isinstance(result, str):
                result = json.loads(result)
            return result if isinstance(result, list) else []
        except Exception as e:
            print(f"niftyterminal: failed to parse response from {url}: {e}", file=sys.stderr)
            return []

    def _post(self, url: str, data: dict) -> list:
        import sys
        try:
            response = self.session.post(url, json=data)
        except Exception as e:
            print(f"niftyterminal: request to {url} failed: {e}", file=sys.stderr)
            return []
        return self._parse_response(response, url)

    async def _apost(self, url: str, data: dict) -> list:
        import sys
        try:
            response = await self.asession.post(url, json=data)
        except Exception as e:
            print(f"niftyterminal: request to {url} failed: {e}", file=sys.stderr)
            return []
        return self._parse_response(response, url)
    
    def fetch_history(self, index_symbol: str, start_date: str, end_date: str) -> list:
        return self._post(NIFTY_INDEX_HISTORY_URL, self._build_cinfo(index_symbol, start_date, end_date))

    async def afetch_history(self, index_symbol: str, start_date: str, end_date: str) -> list:
        return await self._apost(NIFTY_INDEX_HISTORY_URL, self._build_cinfo(index_symbol, start_date, end_date))
    
    def fetch_pe_pb_div(self, index_symbol: str, start_date: str, end_date: str) -> list:
        return self._post(NIFTY_INDEX_PE_PB_DIV_URL, self._build_cinfo(index_symbol, start_date, end_date))

    async def afetch_pe_pb_div(self, index_symbol: str, start_date: str, end_date: str) -> list:
        return await self._apost(NIFTY_INDEX_PE_PB_DIV_URL, self._build_cinfo(index_symbol, start_date, end_date))
    
    def fetch_total_returns(self, index_symbol: str, start_date: str, end_date: str) -> list:
        return self._post(NIFTY_INDEX_TOTAL_RETURNS_URL, self._build_cinfo(index_symbol, start_date, end_date))

    async def afetch_total_returns(self, index_symbol: str, start_date: str, end_date: str) -> list:
        return await self._apost(NIFTY_INDEX_TOTAL_RETURNS_URL, self._build_cinfo(index_symbol, start_date, end_date))
