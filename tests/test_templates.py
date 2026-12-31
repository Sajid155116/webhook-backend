import pytest
from app.core.templates import TemplateRenderError, build_event_context, render_json, render_string

CONTEXT = build_event_context(
    event_id="evt_123",
    event_type="order.created",
    timestamp="2026-12-30T10:00:00Z",
    data={"order_id": "ORD-1001", "customer": {"name": "John"}, "amount": 500, "paid": True},
)


def test_render_nested_variables() -> None:
    assert render_string("https://client.example.com/orders/{{event.data.order_id}}", CONTEXT) == (
        "https://client.example.com/orders/ORD-1001"
    )
    assert render_string("{{event.data.customer.name}}", CONTEXT) == "John"


def test_missing_variable() -> None:
    with pytest.raises(TemplateRenderError, match="Missing variable"):
        render_string("{{event.data.missing}}", CONTEXT)


def test_delivery_variables() -> None:
    context = build_event_context(
        event_id="evt_123",
        event_type="order.created",
        timestamp="2026-12-30T10:00:00Z",
        data={"order_id": "ORD-1001"},
        delivery_id="del_123",
        attempt_number=2,
    )
    assert render_string("{{delivery.id}}", context) == "del_123"
    assert render_json({"attempt": "{{delivery.attempt_number}}"}, context)["attempt"] == 2


def test_rejects_disallowed_variables() -> None:
    with pytest.raises(TemplateRenderError, match="not allowed"):
        render_string("{{os.environ}}", CONTEXT)


def test_json_preserves_numeric_and_boolean_types() -> None:
    rendered = render_json(
        {
            "reference": "{{event.data.order_id}}",
            "amount": "{{event.data.amount}}",
            "paid": "{{event.data.paid}}",
            "label": "order-{{event.data.order_id}}",
        },
        CONTEXT,
    )
    assert rendered["amount"] == 500
    assert rendered["paid"] is True
    assert rendered["label"] == "order-ORD-1001"
