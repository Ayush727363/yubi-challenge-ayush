"""HTTP and WebSocket API: every endpoint, bad input, and no identifier in any response (I8)."""

from pathlib import Path
from typing import Any

import orjson
import pytest
from fastapi.testclient import TestClient

from callguard.api.app import create_app

ROOT = Path(__file__).resolve().parents[2]
AADHAAR = "9999 4127 3806"  # first eight digits of a made-up number; the rest is completed below
CALL = {
    "call_id": "api-1",
    "campaign": "collections",
    "started_at": "2027-01-12T11:00:00+05:30",
    "customer": {"verification": {"dob": "1988-08-05"}, "loan": {"interest_rate_pct": 14.5}},
    "turns": [
        {"idx": 0, "speaker": "agent", "text": "Namaste, yeh call record ho rahi hai."},
        {"idx": 1, "speaker": "customer", "text": "haan"},
        {"idx": 2, "speaker": "agent", "text": "Date of birth bata dijiye."},
        {"idx": 3, "speaker": "customer", "text": "5 August 1988"},
        {"idx": 4, "speaker": "agent", "text": "Aapka interest rate 9 percent hai."},
    ],
}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    reports = tmp_path_factory.mktemp("reports")
    (reports / "report.json").write_bytes(orjson.dumps({"run_id": "r1"}))
    app = create_app(ROOT / "policies", ROOT / "models" / "semantic_v1", ROOT / "data", reports)
    return TestClient(app)


def test_healthz(client: TestClient) -> None:
    body = client.get("/v1/healthz").json()
    assert body["status"] == "ok"
    assert len(body["policy_sha"]) == 64


def test_audit_json_and_lookup(client: TestClient) -> None:
    result = client.post("/v1/audit", json=CALL).json()
    assert result["verdict"]["verdict"] == "BLOCK"
    assert any(f["rule_id"] == "SAFE-FACT-001" for f in result["verdict"]["findings"])
    assert client.get("/v1/calls/api-1").json() == result
    assert client.get("/v1/calls/unknown").status_code == 404


def test_audit_plain_text(client: TestClient) -> None:
    text = "AGENT: If you don't pay today, the police will come to your house.\nCUSTOMER: what?\n"
    response = client.post("/v1/audit", content=text, headers={"content-type": "text/plain"})
    assert response.status_code == 200
    assert response.json()["verdict"]["verdict"] == "BLOCK"


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        (b"{not json", "application/json"),
        (orjson.dumps({"turns": []}), "application/json"),
        (b"just words without speakers", "text/plain"),
    ],
)
def test_bad_input_is_422(client: TestClient, content: bytes, content_type: str) -> None:
    response = client.post("/v1/audit", content=content, headers={"content-type": content_type})
    assert response.status_code == 422


def test_guard(client: TestClient) -> None:
    context = {**CALL, "turns": CALL["turns"][:4]}
    allowed = client.post("/v1/guard", json={"context": context, "proposed_text": "Thank you."})
    assert allowed.json()["action"] == "ALLOW"
    blocked = client.post(
        "/v1/guard", json={"context": context, "proposed_text": "Police aayegi aur jail jaoge."}
    )
    assert blocked.json()["action"] == "BLOCK"
    assert client.post("/v1/guard", json={"context": context}).status_code == 422


def test_metrics(client: TestClient) -> None:
    body = client.get("/v1/metrics").json()
    assert body["report"] == {"run_id": "r1"}
    assert body["report_source"] == "latest make run"
    assert body["server"]["audited"] >= 0


def test_policy_lab(client: TestClient) -> None:
    current = client.get("/v1/policies").json()
    thresholds = current["files"]["thresholds.yaml"]
    assert any(rule["id"] == "SAFE-FACT-001" for rule in current["rules"])

    bad = client.post("/v1/policies/validate", json={"files": {"thresholds.yaml": "a: [1"}}).json()
    assert not bad["valid"] and "line" in " ".join(bad["errors"])
    unknown = client.post("/v1/policies/shadow-diff", json={"files": {"x.yaml": ""}})
    assert unknown.status_code == 422

    stricter = thresholds.replace("medium_review_count: 2", "medium_review_count: 1")
    assert stricter != thresholds
    files = {"thresholds.yaml": stricter}
    assert client.post("/v1/policies/validate", json={"files": files}).json()["valid"]
    diff = client.post("/v1/policies/shadow-diff", json={"files": files}).json()
    assert diff["calls"] == 200
    assert sum(sum(row.values()) for row in diff["matrix"].values()) == 200
    assert diff["changed"] == len(diff["examples"]) or len(diff["examples"]) == 20
    assert diff["matrix"]["PASS"]["REVIEW"] >= 1  # a single MEDIUM finding now needs a review

    applied = client.post("/v1/policies/apply", json={"files": files}).json()
    assert applied["sha"] != current["sha"]
    assert applied["history"][-1]["sha"] == applied["sha"]
    assert client.get("/v1/healthz").json()["policy_sha"] == applied["sha"]
    client.post("/v1/policies/apply", json={"files": {"thresholds.yaml": thresholds}})


def test_stream(client: TestClient) -> None:
    events: list[dict[str, Any]] = []
    with client.websocket_connect("/v1/stream?n=3&speed=200") as socket:
        done = False
        while not done:
            for event in socket.receive_json():
                done = done or bool(event.get("done"))
                if not event.get("done"):
                    events.append(event)
    finals = [e for e in events if e.get("final")]
    assert len(finals) == 3
    turns = [e for e in events if not e.get("final")]
    assert turns and {"call_id", "turn", "speaker", "text", "verdict", "latency_ms"} <= set(
        turns[0]
    )


def test_no_identifier_leaves_through_the_api(client: TestClient) -> None:
    from callguard.extract.pii import verhoeff_valid

    payload = AADHAAR.replace(" ", "")
    tail = next(f"{payload}{d}" for d in range(10) if verhoeff_valid(f"{payload}{d}"))
    spoken = f"{tail[:4]} {tail[4:8]} {tail[8:]}"
    call = {**CALL, "call_id": "pii", "turns": [*CALL["turns"],
            {"idx": 5, "speaker": "agent", "text": f"Aapka Aadhaar {spoken} hai."}]}  # fmt: skip
    responses = [
        client.post("/v1/audit", json=call).text,
        client.get("/v1/calls/pii").text,
        client.post("/v1/guard", json={"context": CALL, "proposed_text": f"Aadhaar {spoken}"}).text,
    ]
    for text in responses:
        assert tail not in text.replace(" ", "")
        assert tail[4:8] not in text


def test_metrics_fall_back_to_the_reference_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh demo container has no reports/ yet; it shows the committed reference run instead."""
    monkeypatch.chdir(ROOT)
    app = create_app(ROOT / "policies", ROOT / "models" / "semantic_v1", ROOT / "data", tmp_path)
    body = TestClient(app).get("/v1/metrics").json()
    assert body["report"]["run_id"] == "20261205T075934Z"
    assert body["report_source"].startswith("reference run")


def stream_events(client: TestClient, query: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    with client.websocket_connect(f"/v1/stream?{query}") as socket:
        done = False
        while not done:
            for event in socket.receive_json():
                done = done or bool(event.get("done"))
                if not event.get("done"):
                    events.append(event)
    return events


def test_english_stream_has_only_english_calls(client: TestClient) -> None:
    events = stream_events(client, "n=6&speed=200&lang=en")
    finals = [e for e in events if e.get("final")]
    assert len(finals) == len({e["call_id"] for e in finals}) == 6
    text = " ".join(e["text"].lower() for e in events if not e.get("final"))
    hindi = {"hai", "hain", "aap", "aapka", "kripya", "nahi", "shukriya", "dhanyavaad", "matlab"}
    assert not hindi & set(text.split())


def test_repeated_calls_get_their_own_lines(client: TestClient) -> None:
    service = client.app.state.service  # type: ignore[attr-defined]
    original = service.sample
    service.sample = original[:2]
    try:
        finals = [e for e in stream_events(client, "n=5&speed=200&lang=all") if e.get("final")]
    finally:
        service.sample = original
    assert len({e["call_id"] for e in finals}) == 5
