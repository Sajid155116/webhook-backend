import json
import re
from typing import Any

PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)*)\s*\}\}")
FULL_PLACEHOLDER_PATTERN = re.compile(r"^\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)*)\s*\}\}$")
UNSAFE_TEMPLATE_PATTERN = re.compile(r"(\{%|%\}|\$\{|<%|%>)")
ALLOWED_ROOTS = {
    "event": {"id", "type", "timestamp", "data"},
    "delivery": {"id", "attempt_number"},
}


class TemplateRenderError(ValueError):
    pass


def build_event_context(
    *,
    event_id: str,
    event_type: str,
    timestamp: str,
    data: dict[str, Any],
    delivery_id: str | None = None,
    attempt_number: int | None = None,
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "event": {
            "id": event_id,
            "type": event_type,
            "timestamp": timestamp,
            "data": data,
        }
    }
    if delivery_id is not None or attempt_number is not None:
        context["delivery"] = {
            "id": delivery_id or "",
            "attempt_number": attempt_number or 0,
        }
    return context


def render_string(template: str, context: dict[str, Any]) -> str:
    _assert_safe_template(template)

    def replace(match: re.Match[str]) -> str:
        value = resolve_variable(match.group(1), context)
        if isinstance(value, (dict, list)):
            return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    rendered = PLACEHOLDER_PATTERN.sub(replace, template)
    if "{{" in rendered or "}}" in rendered:
        raise TemplateRenderError("Template contains an invalid or unresolved placeholder")
    return rendered


def render_json(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        full_match = FULL_PLACEHOLDER_PATTERN.fullmatch(stripped)
        if full_match:
            return resolve_variable(full_match.group(1), context)
        return render_string(value, context)
    if isinstance(value, list):
        return [render_json(item, context) for item in value]
    if isinstance(value, dict):
        return {key: render_json(item, context) for key, item in value.items()}
    return value


def resolve_variable(path: str, context: dict[str, Any]) -> Any:
    parts = path.split(".")
    if not parts or parts[0] not in ALLOWED_ROOTS:
        raise TemplateRenderError(f"Variable '{path}' is not allowed")
    if len(parts) == 1:
        raise TemplateRenderError(f"Variable '{path}' must include a field")
    allowed_fields = ALLOWED_ROOTS[parts[0]]
    if parts[1] not in allowed_fields:
        raise TemplateRenderError(f"Variable '{path}' is not allowed")
    if parts[0] == "event" and parts[1] != "data" and len(parts) > 2:
        raise TemplateRenderError(f"Variable '{path}' is not allowed")
    if parts[0] == "delivery" and len(parts) > 2:
        raise TemplateRenderError(f"Variable '{path}' is not allowed")

    current: Any = context
    for part in parts:
        if not isinstance(current, dict) or part not in current:
            raise TemplateRenderError(f"Missing variable '{path}'")
        current = current[part]
    return current


def collect_variables(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.extend(PLACEHOLDER_PATTERN.findall(value))
    elif isinstance(value, list):
        for item in value:
            found.extend(collect_variables(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(collect_variables(item))
    return found


def _assert_safe_template(template: str) -> None:
    if UNSAFE_TEMPLATE_PATTERN.search(template):
        raise TemplateRenderError("Template expressions are not allowed")
