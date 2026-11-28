"""stdio service for an isolated single-owner Hermes gateway only."""

import os
from urllib.parse import quote
import httpx
from mcp.server.fastmcp import FastMCP

server = FastMCP("Vision")


def request(method, path, **kwargs):
    # Identity comes from the dedicated launcher, never from model arguments.
    owner = os.environ.get("HERMES_ALLOWED_USER_ID")
    if not owner or owner != os.environ.get("HERMES_GATEWAY_OWNER_ID"):
        raise PermissionError("Privater Gateway nicht bestätigt")
    token = os.environ["HERMES_MCP_TOKEN"]
    with httpx.Client(
        base_url="http://127.0.0.1:8765",
        headers={"Authorization": "Bearer " + token},
        timeout=10,
    ) as client:
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()


@server.tool()
def get_agenda(start: str, end: str):
    return request("GET", "/v1/agenda", params={"from": start, "to": end})


@server.tool()
def get_open_tasks():
    return [
        t
        for t in request("GET", "/v1/tasks")
        if t["status"] not in {"manual_done", "confirmed_done"}
    ]


@server.tool()
def get_case(case_id: str):
    return request("GET", "/v1/cases/" + quote(case_id, safe=""))


@server.tool()
def search_authorized_items(query: str):
    return request("GET", "/v1/search", params={"q": query})


@server.tool()
def capture_text(account_id: str, delivery_id: str, text: str):
    return request(
        "POST",
        "/v1/hermes/capture",
        json={"account_id": account_id, "delivery_id": delivery_id, "text": text},
    )


@server.tool()
def create_calendar_proposal(account_id: str, delivery_id: str, title: str):
    return capture_text(account_id, delivery_id, "Terminvorschlag: " + title)


@server.tool()
def list_pending_approvals():
    return [a for a in request("GET", "/v1/approvals") if a["status"] == "pending"]


@server.tool()
def get_digest():
    return request("GET", "/v1/overview")


@server.tool()
def complete_task(task_id: str):
    return request("POST", "/v1/tasks/" + quote(task_id, safe="") + "/complete")


if __name__ == "__main__":
    server.run(transport="stdio")
