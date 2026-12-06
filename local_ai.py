"""Optional local-only AI assistance through an Ollama loopback service."""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path


MODEL_NAME = "llama3.2"
HOST = "127.0.0.1"
PORT = 11434
MAX_RESPONSE_BYTES = 1_000_000
MODEL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class LocalAIError(RuntimeError):
    """Raised when the local model cannot provide a usable response."""


def answer_question(
    report: Mapping[str, str],
    question: str,
    model_name: str = MODEL_NAME,
) -> str:
    prompt_question = question.strip()
    if not prompt_question:
        raise ValueError("Enter a question about the current device report.")
    if len(prompt_question) > 1200:
        raise ValueError("The question must be 1,200 characters or fewer.")
    if not MODEL_NAME_PATTERN.fullmatch(model_name):
        raise ValueError("The selected local model name is invalid.")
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
        {"model": model_name, "prompt": prompt, "stream": False}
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


def import_gguf_model(model_path: str | Path) -> str:
    path = Path(model_path).expanduser().resolve()
    if path.suffix.casefold() != ".gguf" or not path.is_file():
        raise ValueError("Choose an existing GGUF model file.")
    try:
        model_size = path.stat().st_size
    except OSError as exc:
        raise LocalAIError("The selected GGUF model file could not be read.") from exc
    if model_size == 0:
        raise ValueError("The selected GGUF model file is empty.")
    path_text = str(path)
    if any(character in path_text for character in ('"', "\r", "\n")):
        raise ValueError("This GGUF file path cannot be represented safely in an Ollama Modelfile.")

    ollama = shutil.which("ollama")
    if ollama is None:
        raise LocalAIError(
            "The Ollama command-line tool is not installed. Install Ollama locally, "
            "then retry the GGUF import."
        )

    model_slug = re.sub(r"[^a-z0-9._-]+", "-", path.stem.casefold()).strip("-._")
    model_slug = (model_slug or "model")[:32]
    model_name = f"deviceglance-{model_slug}-{uuid.uuid4().hex[:8]}"
    from_value = f'"{path_text}"' if any(character.isspace() for character in path_text) else path_text
    environment = os.environ.copy()
    environment["OLLAMA_HOST"] = f"{HOST}:{PORT}"

    try:
        with tempfile.TemporaryDirectory(prefix="deviceglance-gguf-") as directory:
            modelfile = Path(directory) / "Modelfile"
            modelfile.write_text(f"FROM {from_value}\n", encoding="utf-8")
            result = subprocess.run(
                [ollama, "create", model_name, "-f", str(modelfile)],
                capture_output=True,
                text=True,
                timeout=3600,
                check=False,
                env=environment,
            )
    except subprocess.TimeoutExpired as exc:
        raise LocalAIError(
            "GGUF import exceeded one hour and was stopped. Ollama may still need "
            "time to finish processing the model."
        ) from exc
    except OSError as exc:
        raise LocalAIError(f"Could not run Ollama to import the GGUF model: {exc}") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        if detail:
            detail = detail[-1000:]
        raise LocalAIError(
            "Ollama could not import the selected GGUF model."
            + (f" {detail}" if detail else "")
        )
    return model_name
