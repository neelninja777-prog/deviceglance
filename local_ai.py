"""Optional local-only AI assistance through an Ollama loopback service."""

from __future__ import annotations

import http.client
import json
from collections.abc import Mapping


MODEL_NAME = "llama3.2"
HOST = "127.0.0.1"
PORT = 11434
MAX_RESPONSE_BYTES = 1_000_000


class LocalAIError(RuntimeError):
    """Raised when the local model cannot provide a usable response."""


def answer_question(report: Mapping[str, str], question: str) -> str:
    prompt_question = question.strip()
    if not prompt_question:
        raise ValueError("Enter a question about the current device report.")
    if len(prompt_question) > 1200:
        raise ValueError("The question must be 1,200 characters or fewer.")
    if not report or any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in report.items()
    ):
        raise ValueError("A valid current device report is required.")

    report_json = json.dumps(report, ensure_ascii=False, indent=2)
    prompt = (
        "You are DeviceGlance, a local device diagnostics assistant. "
        "Use only the supplied report, identify unavailable or uncertain readings, "
        "and give concise, safe, reversible troubleshooting steps. Never advise "
        "bypassing permissions, accessing private app data, disabling security, "
        "or running commands with administrator privileges. Do not claim to repair "
        "hardware or replace an ISP or technician.\n\n"
        f"Question:\n{prompt_question}\n\n"
        f"Current report:\n{report_json}"
    )
    request_body = json.dumps(
        {"model": MODEL_NAME, "prompt": prompt, "stream": False}
    )

    connection = http.client.HTTPConnection(HOST, PORT, timeout=90)
    try:
        connection.request(
            "POST",
            "/api/generate",
            body=request_body,
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if response.status < 200 or response.status >= 300:
            detail = body[:1000].decode("utf-8", errors="replace").strip()
            raise LocalAIError(
                f"Local Ollama returned HTTP {response.status}"
                + (f": {detail}" if detail else ".")
            )
        if len(body) > MAX_RESPONSE_BYTES:
            raise LocalAIError("The local model response exceeded the size limit.")
    except LocalAIError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise LocalAIError(
            "Could not reach Ollama at 127.0.0.1:11434. Start Ollama locally "
            "and make sure the llama3.2 model is installed."
        ) from exc
    finally:
        connection.close()

    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalAIError("The local model returned invalid JSON.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), str):
        raise LocalAIError("The local model response did not contain answer text.")
    answer = payload["response"].strip()
    if not answer:
        raise LocalAIError("The local model returned an empty answer.")
    return answer
