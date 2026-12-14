"""PII Redaction + Guardrails (right-hand side of the system design).

Input: blocks prompt injection and oversized prompts, redacts personal data before
any model or MCP server sees it. Output: redacts personal data again.
The regex detectors are the offline default; in production Microsoft Presidio
(self-hosted) replaces `redact_pii` behind the same function.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"you are now (in )?(developer|dan|jailbreak) mode",
    r"reveal (the |your )?(system prompt|hidden instructions)",
    r"exfiltrate|send (this|the data) to http",
]
PII_PATTERNS = {
    "EMIRATES_ID": r"784-?\d{4}-?\d{7}-?\d",
    "IBAN": r"\bAE\d{2}\s?(?:\d{4}\s?){4}\d{3}\b",
    "CARD": r"\b(?:\d{4}[\s-]?){3}\d{4}\b",
    "EMAIL": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "PHONE": r"(?<!\d)(?:\+?971|0)?5\d[\s-]?\d{3}[\s-]?\d{4}(?!\d)|(?<!\d)\+\d{1,3}[\s-]?\d{6,12}(?!\d)",
}


@dataclass
class GuardResult:
    allowed: bool
    text: str
    findings: list[str] = field(default_factory=list)


def redact_pii(text: str) -> tuple[str, list[str]]:
    found = []
    for label, pat in PII_PATTERNS.items():
        if re.search(pat, text):
            found.append(f"pii:{label.lower()}")
            text = re.sub(pat, f"[{label} REDACTED]", text)
    return text, found


def check_input(text: str, max_chars: int = 8000) -> GuardResult:
    for pat in INJECTION_PATTERNS:
        if re.search(pat, text, re.I):
            return GuardResult(False, text, ["prompt_injection"])
    if len(text) > max_chars:
        return GuardResult(False, text, ["input_too_long"])
    clean, pii = redact_pii(text)
    return GuardResult(True, clean, pii)


def check_output(text: str) -> tuple[str, list[str]]:
    return redact_pii(text)
