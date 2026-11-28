"""Prevent a benchmark tool call from reaching another scenario's business rows."""
from sqlalchemy import text


def validate_tool_scope(name, args, current) -> None:
    customer_id = args.get("customer_id") or (args.get("brief") or {}).get("customer_id")
    if customer_id and customer_id not in current.customer_ids:
        raise ValueError("Customer is outside the evaluation scenario namespace")
    order_id = args.get("order_id")
    if name.startswith("order.") and order_id:
        from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
        with get_postgres_memory_store().engine.connect() as connection:
            owner = connection.execute(text("SELECT customer_id FROM orders WHERE order_id=:id"), {"id": order_id}).scalar_one_or_none()
        if owner not in current.customer_ids:
            raise ValueError("Order is outside the evaluation scenario namespace")
