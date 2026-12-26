"""Cliente HTTP com retry, backoff e cache TTL curto.

Todas as fontes usadas por este servidor são públicas e não exigem credencial.
O cliente existe para absorver a instabilidade real dessas APIs: limites de
requisição, timeouts esporádicos e 5xx transitórios.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any
from urllib.parse import urlencode, urljoin, urlparse

import httpx

# O servidor fala JSON-RPC em stdout; log de requisição do httpx vai para stderr
# e polui o transporte. Mantenha em WARNING.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

USER_AGENT = "licitacoes-mcp/0.1.0 (+https://github.com/cYoren/licitacoes-mcp)"
MIN_PAGE_SIZE = 10
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
MAX_CACHE_ENTRIES = 512
ALLOWED_HOSTS = {"pncp.gov.br", "dadosabertos.compras.gov.br"}
_MISSING = object()


class ApiError(RuntimeError):
    """Falha definitiva ao consultar uma fonte pública."""


class ApiClient:
    def __init__(self, timeout: float = 45.0, retries: int = 3, cache_ttl: float = 120.0) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._retries = retries
        self._cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._inflight: dict[str, threading.Lock] = {}

    def close(self) -> None:
        self._client.close()

    def _cache_get(self, key: str) -> Any:
        with self._lock:
            hit = self._cache.get(key)
        if hit and (time.monotonic() - hit[0]) < self._cache_ttl:
            return hit[1]
        return _MISSING

    def _cache_put(self, key: str, value: Any) -> None:
        with self._lock:
            self._cache[key] = (time.monotonic(), value)
            while len(self._cache) > MAX_CACHE_ENTRIES:
                self._cache.pop(next(iter(self._cache)))

    def _get_following_same_host(self, url: str, params: dict[str, Any]) -> httpx.Response:
        """GET following at most 3 redirects, only within the official hosts.

        A compromised or misconfigured upstream must not be able to bounce
        this client at an internal address: the Location host is checked
        before the next request is made, not after.
        """
        current, current_params = url, params
        for _ in range(4):
            if urlparse(current).hostname not in ALLOWED_HOSTS:
                raise ApiError(f"host nao oficial recusado: {current}")
            response = self._client.get(current, params=current_params)
            if response.status_code not in (301, 302, 303, 307, 308):
                return response
            location = response.headers.get("location")
            if not location:
                return response
            current = urljoin(current, location)
            current_params = {}
        raise ApiError(f"redirecionamentos demais a partir de {url}")

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        """GET que devolve JSON, ou ``None`` para 204 sem corpo."""
        params = {k: v for k, v in (params or {}).items() if v is not None}
        key = f"{url}?{urlencode(sorted(params.items()))}"
        cached = self._cache_get(key)
        if cached is not _MISSING:
            return cached
        # Singleflight: concurrent duplicate GETs share one upstream call,
        # which also respects the sources' real rate limits.
        with self._lock:
            flight = self._inflight.setdefault(key, threading.Lock())
        with flight:
            cached = self._cache_get(key)
            if cached is not _MISSING:
                return cached
            return self._get_json_uncached(url, params, key)

    def _get_json_uncached(self, url: str, params: dict[str, Any], key: str) -> Any:
        last_error = "falha desconhecida"
        for attempt in range(self._retries + 1):
            try:
                response = self._get_following_same_host(url, params)
                if response.status_code in RETRY_STATUS and attempt < self._retries:
                    time.sleep(0.6 * (2**attempt))
                    continue
                response.raise_for_status()
                if len(response.content) > MAX_RESPONSE_BYTES:
                    raise ApiError(
                        f"resposta de {url} excede {MAX_RESPONSE_BYTES} bytes; "
                        "reduza o tamanho da pagina e tente de novo"
                    )
                try:
                    data = response.json() if response.content else None
                except ValueError as exc:
                    raise ApiError(
                        f"resposta de {url} nao e JSON valido; a fonte pode estar "
                        "fora do ar, tente de novo em alguns minutos"
                    ) from exc
                self._cache_put(key, data)
                return data
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text[:300].replace("\n", " ")
                raise ApiError(
                    f"{exc.response.status_code} em {url}: {detail}"
                ) from exc
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self._retries:
                    time.sleep(0.6 * (2**attempt))
                    continue
        raise ApiError(f"sem resposta de {url} apos {self._retries + 1} tentativas ({last_error})")


def page_size(value: int) -> int:
    """Ambas as fontes exigem ``tamanhoPagina`` de no mínimo 10."""
    return max(MIN_PAGE_SIZE, min(int(value), 500))
