"""HTTP admission ordering, isolated apps and sanitized error projections."""

import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tools.candidate_console.app import create_app
from tools.candidate_console.boundary import BODY_LIMIT, RequestBoundary
from tools.candidate_console.models import PrepareSelection


def client(config):
    result = TestClient(
        create_app(config), base_url=config.browser_origin, raise_server_exceptions=False
    )
    result.headers.update(
        {
            "Authorization": "Bearer " + Path(config.auth_token_file).read_text(),
            "Origin": config.browser_origin,
        }
    )
    return result


def test_auth_before_any_body_receive_and_stream_limit(console_config):
    calls = []

    async def business(scope, receive, send):
        calls.append("business")

    app = RequestBoundary(business, config=console_config, token="test-token")

    async def invoke(auth, chunks):
        sent = []

        async def receive():
            calls.append("receive")
            return chunks.pop(0)

        async def send(message):
            sent.append(message)

        await app(
            {
                "type": "http",
                "path": "/api/preparations",
                "method": "POST",
                "headers": [
                    (b"host", b"127.0.0.1:8740"),
                    (b"origin", console_config.browser_origin.encode()),
                    (b"content-type", b"application/json"),
                    (b"content-length", b"1"),
                    (b"authorization", auth),
                ],
            },
            receive,
            send,
        )
        return sent[0]["status"]

    assert asyncio.run(invoke(b"wrong", [])) == 401
    assert calls == []
    assert (
        asyncio.run(
            invoke(
                b"Bearer test-token",
                [
                    {"type": "http.request", "body": b"{" * BODY_LIMIT, "more_body": True},
                    {"type": "http.request", "body": b"x", "more_body": False},
                ],
            )
        )
        == 413
    )
    assert calls == ["receive", "receive"]


@pytest.mark.parametrize("port", [8740, 9123])
def test_rejected_browser_host_shows_bind_url_without_changing_admission(console_config, port):
    """Reverting the fix loses the plain-text bind URL; other admission stays unchanged."""
    config = console_config.model_copy(update={"port": port})
    api = client(config)
    headers = {"Host": f"localhost:{port}", "Accept": "text/html,application/xhtml+xml"}
    response = api.get("/", headers=headers)
    assert response.status_code == 403
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.text == f"Request host is not allowed.\nOpen http://127.0.0.1:{port}/\n"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "location" not in response.headers
    allowed = api.get("/", headers={**headers, "Host": f"127.0.0.1:{port}"})
    assert allowed.status_code == 200
    assert allowed.headers["content-type"].startswith("text/html")
    for refused in (
        api.get("/api/choices", headers=headers),
        api.get("/", headers={**headers, "Accept": "application/json"}),
        api.get("/", headers={**headers, "Forwarded": "host=localhost"}),
        api.get("/", headers={**headers, "X-Forwarded-Host": "localhost"}),
        api.get("/", headers=[*headers.items(), ("Host", "evil.invalid")]),
        api.post("/", headers=headers),
    ):
        assert refused.status_code == 403
        assert refused.json() == {
            "error": {"code": "host", "message": "request host is not allowed"}
        }


def test_host_origin_content_and_sanitized_errors(console_config):
    api = client(console_config)
    assert api.get("/api/choices").status_code == 200
    assert api.get("/api/choices", headers={"Host": "evil.invalid"}).status_code == 403
    assert (
        api.get("/api/choices", headers={"X-Forwarded-Host": "127.0.0.1:8740"}).status_code == 403
    )
    assert api.get("/api/choices", headers={"Origin": "null"}).status_code == 403
    assert api.post("/api/preparations", content="{", headers={"Origin": ""}).status_code == 403
    assert (
        api.post(
            "/api/preparations", content="{", headers={"Content-Type": "text/plain"}
        ).status_code
        == 415
    )
    for response in (
        api.post("/api/preparations", json={"secret": "DO-NOT-ECHO"}),
        api.get("/api/operations/DO-NOT-ECHO"),
        api.get(f"/api/operations/{uuid4()}/log?offset=DO-NOT-ECHO"),
        api.post(
            "/api/preparations",
            content="{DO-NOT-ECHO",
            headers={"Content-Type": "application/json"},
        ),
    ):
        assert response.status_code == 422
        assert "DO-NOT-ECHO" not in response.text
    assert api.get(f"/api/operations/{uuid4()}").status_code == 404
    assert api.get("/docs").status_code == 404
    assert api.get("/llm.json").status_code == 404
    assert api.get("/").headers["cache-control"] == "no-store"


def test_same_uuid_retry_is_native_idempotency(console_config, monkeypatch):
    spawns = []
    monkeypatch.setattr(
        "tools.candidate_operations.submit.spawn", lambda *args: spawns.append(args)
    )
    api = client(console_config)
    selection = PrepareSelection(operation_id=uuid4(), task_id="synthetic", run_name="example")
    response = api.post("/api/preparations", json=selection.model_dump(mode="json"))
    assert response.status_code == 202, response.text
    retry = api.post("/api/preparations", json=selection.model_dump(mode="json"))
    assert retry.status_code == 202 and retry.json()["observation"] == "existing"
    assert len(spawns) == 1
    conflict = selection.model_copy(update={"run_name": "different"})
    assert api.post("/api/preparations", json=conflict.model_dump(mode="json")).status_code == 409


def test_http_policy_refusal_does_not_block_known_id_reads(prepared, monkeypatch):
    service, selection, _ = prepared
    task = service.config.tasks[0].model_copy(
        update={"candidate_environment_names": ("DIFFERENT_KEY",)}
    )
    api = client(service.config.model_copy(update={"tasks": (task,)}))

    def forbidden(*args, **kwargs):
        pytest.fail("unauthorized credential read or submission")

    monkeypatch.setattr("tools.candidate_console.service.credentials", forbidden)
    monkeypatch.setattr("tools.candidate_console.service.submit_operation", forbidden)
    assert api.get(f"/api/preparations/{selection.operation_id}/review").status_code == 409
    assert (
        api.post(
            "/api/candidates",
            json={
                "candidate_operation_id": str(uuid4()),
                "prepare_operation_id": str(selection.operation_id),
                "expected_prepared_digest": "0" * 64,
            },
        ).status_code
        == 409
    )
    assert (
        api.get(f"/api/operations/{selection.operation_id}").json()["native_status"] == "prepared"
    )
    assert "graph_trace" not in api.get(f"/api/operations/{selection.operation_id}").json()
    assert api.get(f"/api/operations/{selection.operation_id}/log").status_code == 200


def test_apps_do_not_share_task_choices(console_config):
    first = client(console_config)
    task = console_config.tasks[0].model_copy(update={"label": "Other task"})
    second = client(console_config.model_copy(update={"tasks": (task,)}))
    assert first.get("/api/choices").json()["tasks"][0]["label"] == "Synthetic task"
    assert second.get("/api/choices").json()["tasks"][0]["label"] == "Other task"


def test_choices_store_id_is_opaque_and_follows_store_identity(console_config, tmp_path):
    """Browser intents are keyed by this id: two stores must differ, one store must not."""
    store = console_config.operation_store
    first = client(console_config).get("/api/choices").json()["operations_store_id"]
    again = client(console_config).get("/api/choices").json()["operations_store_id"]
    moved = console_config.model_copy(
        update={"operation_store": store.model_copy(update={"state_root": str(tmp_path / "s2")})}
    )
    other = client(moved).get("/api/choices").json()["operations_store_id"]
    # Output roots are not the store: editing them and restarting keeps the id, so a
    # retained unresolved launch stays visible and Launch stays blocked.
    (tmp_path / "p2").mkdir()
    (tmp_path / "c2").mkdir()
    rooted = console_config.model_copy(
        update={
            "operation_store": store.model_copy(
                update={
                    "preparation_roots": (*store.preparation_roots, str(tmp_path / "p2")),
                    "candidate_roots": (*store.candidate_roots, str(tmp_path / "c2")),
                }
            )
        }
    )
    kept = client(rooted).get("/api/choices").json()["operations_store_id"]
    assert first == again == kept and first != other
    assert str(tmp_path) not in first and "/" not in first


def test_unknown_operation_is_typed_only_after_a_store_read(prepared, tmp_path):
    """Forget may follow ``unknown_operation`` only; a missing record file is not absence."""
    service, selection, _ = prepared
    api = client(service.config)
    unknown = api.get(f"/api/operations/{uuid4()}")
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "unknown_operation"
    assert api.get(f"/api/operations/{selection.operation_id}").status_code == 200
    # An admitted directory whose record is unreadable must not read as unknown.
    record = Path(service.config.operation_store.state_root) / "operations"
    record = record / str(selection.operation_id) / "request.json"
    record.rename(tmp_path / "request.json.aside")
    hidden = api.get(f"/api/operations/{selection.operation_id}")
    assert hidden.status_code == 404 and hidden.json()["error"]["code"] == "not_found"
    # A store root that is not there cannot prove absence either.
    gone = service.config.operation_store.model_copy(
        update={"state_root": str(tmp_path / "never-created")}
    )
    missing = client(service.config.model_copy(update={"operation_store": gone}))
    response = missing.get(f"/api/operations/{uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_unexpected_failure_has_secured_sanitized_response(console_config, monkeypatch, caplog):
    api = client(console_config)

    def fail(self):
        raise RuntimeError("SECRET-LIKE-EXCEPTION")

    monkeypatch.setattr("tools.candidate_console.service.CandidateConsole.choices", fail)
    response = api.get("/api/choices")
    assert response.status_code == 500
    assert "SECRET-LIKE-EXCEPTION" not in response.text + caplog.text
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_concurrent_same_uuid_admits_once(console_config, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    spawns = []
    monkeypatch.setattr(
        "tools.candidate_operations.submit.spawn", lambda *args: spawns.append(args)
    )
    selection = PrepareSelection(operation_id=uuid4(), task_id="synthetic", run_name="concurrent")

    def submit():
        with client(console_config) as api:
            return api.post("/api/preparations", json=selection.model_dump(mode="json"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: submit(), range(2)))
    assert all(response.status_code == 202 for response in responses)
    assert {response.json()["observation"] for response in responses} == {"starting", "existing"}
    assert len(spawns) == 1


def test_config_loader_refuses_symlink_swap_after_canonical_check(
    console_config, tmp_path, monkeypatch
):
    from tools.candidate_console import files
    from tools.candidate_console.config import load_config

    config_path = tmp_path / "console.json"
    config_path.write_text(console_config.model_dump_json())
    assert load_config(str(config_path)) == console_config
    replacement = tmp_path / "replacement.json"
    replacement.write_text(console_config.model_dump_json())
    original = files.canonical

    def swapped(value):
        path = original(value)
        if path == config_path:
            path.unlink()
            path.symlink_to(replacement)
        return path

    monkeypatch.setattr(files, "canonical", swapped)
    with pytest.raises(OSError):
        load_config(str(config_path))


def test_tokens_route_auth_uuid_and_sanitized_integrity(console_config, monkeypatch):
    """Every boundary refusal precedes reader access; valid GET reaches only token service."""
    from tools.candidate_operations.models import OperationFailure
    from tools.candidate_worker.token_models import CandidateTokenSnapshot

    calls = []

    def tokens(config, operation_id):
        calls.append(operation_id)
        if len(calls) > 1:
            raise OperationFailure("integrity", "/secret/path raw ledger extra DO-NOT-ECHO")
        return CandidateTokenSnapshot(
            observed_at="2026-10-22T12:00:00Z",
            availability="unavailable",
            reason="native_evidence_unavailable",
        )

    monkeypatch.setattr("tools.candidate_console.service.read_operation_tokens", tokens)
    api = client(console_config)
    operation_id = uuid4()
    url = f"/api/operations/{operation_id}/tokens"
    for headers, expected in (
        ({"Authorization": ""}, 401),
        ({"Authorization": "Bearer wrong"}, 401),
        ({"Host": "evil.invalid"}, 403),
        ({"Origin": "null"}, 403),
    ):
        assert api.get(url, headers=headers).status_code == expected
    assert api.get("/api/operations/DO-NOT-ECHO/tokens").status_code == 422
    assert not calls
    response = api.get(url)
    assert response.status_code == 200 and response.json()["availability"] == "unavailable"
    assert calls == [operation_id]
    assert (
        response.headers["cache-control"] == "no-store"
        and "frame-ancestors 'none'" in response.headers["content-security-policy"]
    )
    assert not any(
        key in response.json() for key in ("workspace", "ledger_path", "extra", "components")
    )
    failure = api.get(url)
    assert failure.status_code == 409 and failure.json()["error"]["code"] == "integrity"
    assert "DO-NOT-ECHO" not in failure.text and "/secret/path" not in failure.text


def test_navigation_assets_keep_exact_static_security_boundary(console_config):
    """Missing shell dependencies break navigation; a wildcard leaks adjacent files."""
    api = client(console_config)
    for name in ("session.js", "intent-store.js", "navigation.js", "editor-entry.js"):
        response = api.get("/" + name, headers={"Authorization": ""})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "script-src 'self'" in response.headers["content-security-policy"]
        assert response.headers["x-frame-options"] == "DENY"
        assert api.get("/" + name, headers={"Host": "evil.invalid"}).status_code == 403
    assert api.get("/session.js.map").status_code == 404
    # The header and Home logos are <img> assets: allowlisted by exact name and permitted by
    # img-src 'self' (default-src 'none' alone would block them).
    # icons.js fetches the vendored Lucide sprite at runtime (index.html never names it), so an
    # allowlist omission would silently drop every icon.
    for name in ("siderius-logo-light.svg", "siderius-logo-dark.svg", "icons.svg"):
        response = api.get("/" + name, headers={"Authorization": ""})
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/svg+xml"
        assert "img-src 'self'" in response.headers["content-security-policy"]
    assert api.get("/siderius-logo.svg").status_code == 404
    assert api.get("/../console-contract.md").status_code == 404
    assert api.get("/api/choices", headers={"Authorization": ""}).status_code == 401
