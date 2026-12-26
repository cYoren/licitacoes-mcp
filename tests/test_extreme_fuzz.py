"""Extreme tests: malformed upstream payloads, path injection, client abuse.

Offline only, synthetic payloads, httpx MockTransport. No live source is hit.
"""

from __future__ import annotations

import httpx
import pytest

from licitacoes_mcp import client as client_module
from licitacoes_mcp import sources
from licitacoes_mcp.client import ApiClient, ApiError


def _client(monkeypatch: pytest.MonkeyPatch, handler, **kwargs) -> ApiClient:
    real_client = httpx.Client

    def factory(**_ignored):
        return real_client(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            trust_env=False,
        )

    monkeypatch.setattr(client_module.httpx, "Client", factory)
    return ApiClient(retries=0, **kwargs)


@pytest.mark.parametrize(
    "cnpj",
    ["../../etc", "123", "1234567800019a", "12.345.678/0001-95/../../x", "", "123456780001950"],
)
def test_url_contratacao_rejects_non_cnpj(cnpj: str) -> None:
    with pytest.raises(ValueError):
        sources.url_contratacao(cnpj, 2026, 1)


def test_url_contratacao_accepts_formatted_cnpj() -> None:
    url = sources.url_contratacao("12.345.678/0001-95", 2026, 7)
    assert url.endswith("/orgaos/12345678000195/compras/2026/7")


@pytest.mark.parametrize("ano,sequencial", [(0, 1), (1800, 1), (9999, 1), (2026, 0), (2026, -1)])
def test_url_contratacao_rejects_implausible_year_and_sequence(ano: int, sequencial: int) -> None:
    with pytest.raises(ValueError):
        sources.url_contratacao("12345678000195", ano, sequencial)


def test_link_pncp_never_escapes_pncp_path() -> None:
    for cnpj, ano, seq in [("../../evil", 2026, 1), ("12345678000195", "../../evil", 1), (None, 1, 1)]:
        link = sources.link_pncp(cnpj, ano, seq)  # type: ignore[arg-type]
        assert link == "https://pncp.gov.br" or link.startswith(
            "https://pncp.gov.br/app/editais/12345678000195/"
        )
        assert ".." not in link


@pytest.mark.parametrize(
    "data",
    ["texto", 42, {"data": "nao-e-lista"}, {"data": {"a": 1}}, {"resultado": [1, "x", None]}],
)
def test_envelope_survives_malformed_upstream(data: object) -> None:
    out = sources.envelope(data, 1, 10)
    assert isinstance(out["resultados"], list)
    assert isinstance(out["total"], int)


def test_envelope_total_zero_is_not_replaced_by_page_length() -> None:
    out = sources.envelope({"data": [{"a": 1}], "totalRegistros": 0}, 1, 10)
    assert out["total"] == 0


@pytest.mark.parametrize(
    "item",
    [{}, {"orgaoEntidade": "texto", "unidadeOrgao": [1]}, {"orgaoEntidade": None}],
)
def test_resumir_contratacao_survives_malformed_orgao(item: dict) -> None:
    out = sources.resumir_contratacao(item)
    assert out["link_pncp"].startswith("https://pncp.gov.br")


def test_client_invalid_json_is_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _client(monkeypatch, lambda request: httpx.Response(200, text="<html>erro</html>"))
    with pytest.raises(ApiError):
        api.get_json("https://pncp.gov.br/api/search/")


def test_client_refuses_redirect_to_other_host(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})

    api = _client(monkeypatch, handler)
    with pytest.raises(ApiError):
        api.get_json("https://pncp.gov.br/api/search/")
    assert len(seen) == 1


def test_client_follows_redirect_on_same_host(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(302, headers={"Location": "https://pncp.gov.br/new"})
        return httpx.Response(200, json={"ok": True})

    api = _client(monkeypatch, handler)
    assert api.get_json("https://pncp.gov.br/old") == {"ok": True}


def test_client_204_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(204)

    api = _client(monkeypatch, handler)
    assert api.get_json("https://pncp.gov.br/x") is None
    assert api.get_json("https://pncp.gov.br/x") is None
    assert calls == 1


def test_client_cache_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _client(monkeypatch, lambda request: httpx.Response(200, json={"ok": True}))
    for index in range(600):
        api.get_json(f"https://pncp.gov.br/x/{index}")
    assert len(api._cache) <= 512


def test_client_huge_response_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "MAX_RESPONSE_BYTES", 1024, raising=False)
    api = _client(
        monkeypatch,
        lambda request: httpx.Response(200, content=b'{"data":"' + b"x" * 5000 + b'"}'),
    )
    with pytest.raises(ApiError):
        api.get_json("https://pncp.gov.br/big")


def test_client_error_says_status_and_source(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _client(monkeypatch, lambda request: httpx.Response(404, text="nao achei"))
    with pytest.raises(ApiError, match="404"):
        api.get_json("https://pncp.gov.br/missing")


def test_client_concurrent_duplicate_gets_singleflight(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    calls = 0
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        with lock:
            calls += 1
        time.sleep(0.05)
        return httpx.Response(200, json={"ok": True})

    api = _client(monkeypatch, handler)
    results: list[object] = []
    threads = [
        threading.Thread(target=lambda: results.append(api.get_json("https://pncp.gov.br/x")))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [{"ok": True}] * 8
    assert calls == 1


def test_seeded_fuzz_envelope_and_resumir_never_crash() -> None:
    import random

    rng = random.Random(20261226)
    atoms: list[object] = [None, 0, 1, "x", [], {}, [1, "a"], {"data": []}, True, 3.5]
    for _ in range(400):
        data = rng.choice(atoms)
        if isinstance(data, dict):
            data = {rng.choice(["data", "total", "resultado", "items"]): rng.choice(atoms)}
        out = sources.envelope(data, 1, 10)
        assert isinstance(out["resultados"], list)
        item = rng.choice(atoms)
        assert sources.resumir_edital(item)["link_pncp"].startswith("https://pncp.gov.br")  # type: ignore[arg-type]
        assert sources.resumir_contratacao(item)["link_pncp"].startswith("https://pncp.gov.br")  # type: ignore[arg-type]
        link = sources.link_pncp(rng.choice(atoms), rng.choice(atoms), rng.choice(atoms))  # type: ignore[arg-type]
        assert link.startswith("https://pncp.gov.br")
        assert ".." not in link


def test_mcp_tools_survive_malformed_upstream(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for var in list(os.environ):
        if "proxy" in var.lower():
            monkeypatch.delenv(var, raising=False)
    from licitacoes_mcp import server

    monkeypatch.setattr(server, "_get", lambda url, params=None: {"data": "broken", "total": "x"})
    out = server.buscar_editais("saude")
    assert out["resultados"] == []
    monkeypatch.setattr(server, "_get", lambda url, params=None: [{"orgaoEntidade": "broken"}])
    out = server.listar_oportunidades_abertas("2026-12-31")
    assert out["resultados"][0]["link_pncp"] == "https://pncp.gov.br"
