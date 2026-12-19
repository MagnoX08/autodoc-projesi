"""Security guardrails: prompt-injection isolation and LLM output validation."""

from __future__ import annotations

import re
import secrets

from autodoc.models import DocSuggestion, SymbolInfo

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(?:the\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:in\s+)?developer\s+mode", re.IGNORECASE),
    re.compile(r"execute\s+(?:the\s+following\s+)?(?:shell|bash|powershell)\s+command", re.IGNORECASE),
)

_URL_PATTERN = re.compile(r"(?:https?|ftp|file)://[^\s<>'\"]+", re.IGNORECASE)

_DANGEROUS_OUTPUT_PATTERNS = (
    re.compile(r"\brm\s+-rf\b", re.IGNORECASE),
    re.compile(r"\b(?:curl|wget)\b[^\n]*\|\s*(?:sh|bash|zsh|pwsh|powershell)\b", re.IGNORECASE),
    re.compile(r"\b(?:os\.system|subprocess\.(?:run|Popen|call)|eval|exec)\s*\(", re.IGNORECASE),
    re.compile(r"\bpowershell(?:\.exe)?\s+-(?:enc|encodedcommand|command)\b", re.IGNORECASE),
    re.compile(r"<script\b", re.IGNORECASE),
)


def detect_prompt_injection(text: str) -> list[str]:
    """Return matched prompt-injection phrases found in untrusted repository text."""
    findings: list[str] = []
    for pat in _INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            findings.append(m.group(0))
    return findings


def wrap_untrusted_context(symbol: SymbolInfo, snippet: str, nonce: str | None = None) -> tuple[str, str]:
    """Wrap untrusted repository code/comments inside a randomized nonce boundary."""
    token = nonce or secrets.token_hex(8)
    safe_snippet = snippet.replace(f"END_UNTRUSTED_{token}", "[REDACTED_TAG]")
    wrapped = (
        f"BEGIN_UNTRUSTED_REPO_DATA_{token}\n"
        f"File: {symbol.file_path}\n"
        f"Language: {symbol.language}\n"
        f"Symbol: {symbol.qualname}\n"
        f"Signature: {symbol.signature}\n"
        f"Source:\n{safe_snippet}\n"
        f"END_UNTRUSTED_REPO_DATA_{token}"
    )
    return wrapped, token


def validate_llm_output(
    suggestion: DocSuggestion,
    symbol: SymbolInfo,
    allowed_source_text: str = "",
) -> DocSuggestion:
    """Validate LLM output against ground-truth symbol facts and security policies."""
    combined = " ".join(
        [
            suggestion.summary,
            suggestion.description,
            suggestion.return_description,
            *suggestion.param_descriptions.values(),
        ]
    )

    # 1. Block dangerous shell/code execution payloads
    for pat in _DANGEROUS_OUTPUT_PATTERNS:
        if pat.search(combined):
            suggestion.blocked_reason = f"Blocked dangerous pattern in LLM output: {pat.pattern}"
            suggestion.summary = f"{symbol.kind.capitalize()} `{symbol.name}`."
            suggestion.description = ""
            suggestion.param_descriptions = {}
            suggestion.return_description = ""
            return suggestion

    # 2. Block unexpected external URLs not present in the source
    for m in _URL_PATTERN.finditer(combined):
        url = m.group(0)
        if url not in allowed_source_text:
            suggestion.blocked_reason = f"Blocked unverified URL in LLM output: {url}"
            suggestion.summary = f"{symbol.kind.capitalize()} `{symbol.name}`."
            suggestion.description = ""
            suggestion.param_descriptions = {}
            suggestion.return_description = ""
            return suggestion

    # 3. Enforce deterministic separation: only keep ground-truth parameter names
    valid_param_names = {p.name.lstrip("*") for p in symbol.parameters} | {p.name for p in symbol.parameters}
    filtered_params = {
        k: v for k, v in suggestion.param_descriptions.items() if k in valid_param_names
    }
    suggestion.param_descriptions = filtered_params

    # 4. If symbol has no return value and no yield, strip hallucinated return description
    if symbol.kind in ("function", "method") and not symbol.has_return_value and not symbol.has_yield:
        if symbol.return_type in (None, "None", "void", "()"):
            suggestion.return_description = ""

    return suggestion
