"""Rebuild provider-valid conversation history from persisted message rows.

Providers reject tool results that are not preceded by the assistant message that
requested them. Only results are persisted as rows, so the requesting assistant
message is reconstructed here and any incomplete pair is dropped.
"""

from __future__ import annotations

import json
import sqlite3

from app.providers.base import ChatMessage, ToolCallRequest

UNANSWERED_NOTE = (
    "(This request ended without an answer. It is closed: do not work on it unless the user "
    "asks for it again.)"
)


def _stored_arguments(row: sqlite3.Row) -> dict[str, object]:
    try:
        arguments = json.loads(str(row["metadata_json"])).get("arguments")
    except (json.JSONDecodeError, AttributeError):
        return {}
    return arguments if isinstance(arguments, dict) else {}


def history_from_rows(
    rows: list[sqlite3.Row], *, exclude_run_id: str, include_tools: bool
) -> list[ChatMessage]:
    """Convert chronological rows to messages, pairing tool results with their calls.

    A run that failed or returned nothing leaves a question without an answer. Models tend
    to carry out such a question in the next run, so it is closed with a short note.
    """
    history: list[ChatMessage] = []
    open_calls: list[ToolCallRequest] | None = None
    open_run_id: str | None = None
    answered = {
        str(row["run_id"] or "")
        for row in rows
        if str(row["role"]) == "assistant" and str(row["content"]).strip()
    }
    last_index = {str(row["run_id"] or ""): index for index, row in enumerate(rows)}

    def close_if_unanswered(index: int, run_id: str) -> None:
        if run_id and run_id not in answered and last_index[run_id] == index:
            history.append(ChatMessage(role="assistant", content=UNANSWERED_NOTE))

    for index, row in enumerate(rows):
        run_id = str(row["run_id"] or "")
        role = str(row["role"])
        if run_id == exclude_run_id or role not in ("user", "assistant", "tool"):
            continue
        if role != "tool":
            open_calls = None
            if role == "user" or str(row["content"]).strip():
                history.append(ChatMessage(role=role, content=str(row["content"])))
            close_if_unanswered(index, run_id)
            continue
        if not include_tools:
            close_if_unanswered(index, run_id)
            continue
        if open_calls is None or open_run_id != run_id:
            open_calls = []
            open_run_id = run_id
            # model_construct keeps the list reference so later results can extend it.
            history.append(
                ChatMessage.model_construct(role="assistant", content="", tool_calls=open_calls)
            )
        # Provider call IDs can repeat between runs; the row ID is unique.
        call_id = f"hist_{str(row['id']).replace('-', '')}"
        tool_name = str(row["tool_name"] or "tool")
        open_calls.append(
            ToolCallRequest(id=call_id, name=tool_name, arguments=_stored_arguments(row))
        )
        history.append(
            ChatMessage(
                role="tool",
                content=str(row["content"]),
                tool_name=tool_name,
                tool_call_id=call_id,
            )
        )
        close_if_unanswered(index, run_id)
    return history


def repair_tool_pairs(messages: list[ChatMessage]) -> list[ChatMessage]:
    """Drop tool results without a matching call, and calls without a result."""
    repaired: list[ChatMessage] = []
    index = 0
    while index < len(messages):
        msg = messages[index]
        index += 1
        if msg.role == "tool":
            continue
        if not msg.tool_calls:
            repaired.append(msg)
            continue
        results: list[ChatMessage] = []
        while index < len(messages) and messages[index].role == "tool":
            results.append(messages[index])
            index += 1
        wanted = {call.id for call in msg.tool_calls}
        results = [r for r in results if r.tool_call_id in wanted]
        answered = {r.tool_call_id for r in results}
        calls = [call for call in msg.tool_calls if call.id in answered]
        if calls:
            repaired.append(msg.model_copy(update={"tool_calls": calls}))
            repaired.extend(results)
        elif msg.content:
            repaired.append(msg.model_copy(update={"tool_calls": None}))
    return repaired
