import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.shopify import ShopifyConnection
from app.services.shopify_oauth import (
    SHOPIFY_REQUIRED_SCOPE,
    access_token_for_connection,
)

ORDER_REFERENCE = re.compile(r"^#?[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
ALLOWED_ORDER_STATUSES = {
    "AUTHORIZED",
    "PENDING",
    "PAID",
    "PARTIALLY_PAID",
    "PARTIALLY_REFUNDED",
    "REFUNDED",
    "VOIDED",
    "EXPIRED",
    "UNFULFILLED",
    "PARTIALLY_FULFILLED",
    "FULFILLED",
    "RESTOCKED",
    "SCHEDULED",
    "ON_HOLD",
    "IN_PROGRESS",
    "OPEN",
    "CLOSED",
    "CANCELLED",
    "CANCELED",
}
MAX_RESPONSE_BYTES = 512_000


class ShopifyQueryError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class OrderCandidate:
    id: str
    order_name: str
    email: str | None
    phone: str | None
    customer_id: str | None


def find_order_candidate(
    db: Session, workspace_id: str, order_reference: str
) -> OrderCandidate | None:
    reference = order_reference.strip()
    if not ORDER_REFERENCE.fullmatch(reference):
        return None
    connection = _connected_store(db, workspace_id)
    token = access_token_for_connection(db, connection)
    query = """
      query FindOrderCandidate($search: String!) {
        orders(first: 2, query: $search) {
          edges { node { id name email phone customer { id } } }
        }
      }
    """
    response = _graphql(
        db,
        connection,
        token,
        query,
        {"search": f"name:{reference}"},
    )
    edges = _edges(response, "orders")
    if len(edges) != 1:
        return None
    order = edges[0].get("node")
    if not isinstance(order, dict):
        return None
    order_id = order.get("id")
    order_name = order.get("name")
    if not isinstance(order_id, str) or not order_id.startswith("gid://shopify/Order/"):
        return None
    if not isinstance(order_name, str) or len(order_name) > 100:
        return None
    email = order.get("email") if isinstance(order.get("email"), str) else None
    phone = order.get("phone") if isinstance(order.get("phone"), str) else None
    customer = order.get("customer")
    customer_id = customer.get("id") if isinstance(customer, dict) else None
    if not isinstance(customer_id, str) or not customer_id.startswith("gid://shopify/Customer/"):
        customer_id = None
    return OrderCandidate(order_id, order_name, email, phone, customer_id)


def read_order_status(
    db: Session, workspace_id: str, order_id: str
) -> tuple[dict[str, str], datetime]:
    connection = _connected_store(db, workspace_id)
    token = access_token_for_connection(db, connection)
    query = """
      query ReadOrderStatus($id: ID!) {
        node(id: $id) {
          ... on Order {
            id
            name
            createdAt
            displayFulfillmentStatus
            displayFinancialStatus
          }
        }
      }
    """
    response = _graphql(db, connection, token, query, {"id": order_id})
    node = response.get("node")
    if not isinstance(node, dict) or node.get("id") != order_id:
        raise ShopifyQueryError("order_unavailable")
    result: dict[str, str] = {}
    name = node.get("name")
    if isinstance(name, str) and len(name) <= 100:
        result["order_number"] = name
    for field, result_key in (
        ("displayFulfillmentStatus", "fulfillment_status"),
        ("displayFinancialStatus", "payment_status"),
    ):
        value = node.get(field)
        if isinstance(value, str) and value in ALLOWED_ORDER_STATUSES:
            result[result_key] = value
    created_at = node.get("createdAt")
    if isinstance(created_at, str) and len(created_at) <= 40:
        result["created_at"] = created_at
    if "order_number" not in result or not (
        "fulfillment_status" in result or "payment_status" in result
    ):
        raise ShopifyQueryError("order_status_unavailable")
    return result, datetime.now(UTC)


def _connected_store(db: Session, workspace_id: str) -> ShopifyConnection:
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == workspace_id,
            ShopifyConnection.status == "connected",
        )
    )
    if (
        connection is None
        or not connection.token_encrypted
        or SHOPIFY_REQUIRED_SCOPE not in connection.scopes
    ):
        raise ShopifyQueryError("shopify_connection_unavailable")
    return connection


def _graphql(
    db: Session,
    connection: ShopifyConnection,
    token: str,
    query: str,
    variables: dict[str, str],
) -> dict[str, Any]:
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", settings.shopify_api_version):
        raise ShopifyQueryError("shopify_api_version_invalid")
    endpoint = (
        f"https://{connection.shop_domain}/admin/api/"
        f"{settings.shopify_api_version}/graphql.json"
    )
    for attempt in range(2):
        try:
            response = httpx.post(
                endpoint,
                json={"query": query, "variables": variables},
                headers={"X-Shopify-Access-Token": token, "Accept": "application/json"},
                timeout=10.0,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as error:
            if attempt == 0:
                time.sleep(0.2)
                continue
            raise ShopifyQueryError("shopify_unavailable") from error
        if response.status_code in {429, 500, 502, 503, 504} and attempt == 0:
            retry_after = response.headers.get("Retry-After", "0.2")
            try:
                delay = min(2.0, max(0.1, float(retry_after)))
            except ValueError:
                delay = 0.2
            time.sleep(delay)
            continue
        if response.status_code == 401:
            _mark_reauthorization_required(db, connection)
            raise ShopifyQueryError("shopify_reauthorization_required")
        if response.status_code == 403:
            raise ShopifyQueryError("shopify_data_access_denied")
        if not 200 <= response.status_code < 300:
            raise ShopifyQueryError("shopify_unavailable")
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise ShopifyQueryError("shopify_response_too_large")
        try:
            payload = response.json()
        except ValueError as error:
            raise ShopifyQueryError("shopify_response_invalid") from error
        if not isinstance(payload, dict) or payload.get("errors"):
            raise ShopifyQueryError("shopify_query_rejected")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ShopifyQueryError("shopify_response_invalid")
        return data
    raise ShopifyQueryError("shopify_unavailable")


def _mark_reauthorization_required(db: Session, connection: ShopifyConnection) -> None:
    connection.status = "reauth_required"
    connection.token_encrypted = None
    connection.refresh_token_encrypted = None
    connection.token_expires_at = None
    connection.refresh_token_expires_at = None
    connection.token_refresh_started_at = None
    connection.last_error_code = "shopify_auth_rejected"
    connection.updated_at = datetime.now(UTC)
    db.commit()


def _edges(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    connection = data.get(key)
    edges = connection.get("edges") if isinstance(connection, dict) else None
    if not isinstance(edges, list):
        raise ShopifyQueryError("shopify_response_invalid")
    return [edge for edge in edges[:2] if isinstance(edge, dict)]
