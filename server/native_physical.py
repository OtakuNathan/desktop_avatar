"""Native physical channel contribution for the installed Desktop Avatar package.

The provider owns the desktop-avatar WebSocket sidecar subprocess, browser HTTP
assets, and provider-private Unix socket. The Resident owns turn execution,
slash routing, and command-catalog publication.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from collections import deque
from typing import Any, cast
from uuid import uuid4

from pal.channel.contracts import ChannelDeliveryError, EndpointConfig
from pal.channel.native_endpoint_adapter import NativeEndpointAdapter
from pal.channel.native_endpoint_record import read_physical_endpoint
from pal.channel.native_physical_provider import (
    CommandMenu,
    IngressOffer,
    PhysicalBinding,
    PhysicalProvider,
    PhysicalRegistration,
)
from pal.channel.native_physical_queue import (
    NativeBody,
    NativeFrame,
    SLEEP_NOTICE_TEXT,
    TaskRouteRefused,
)
from pal.channel.tool_echo import render_tool_echo
from pal.execution.native_approval import Card, Decision, attach_presenter
from pal.foundation import EventEnvelope
from pal.shared.enums import EventKind, SourceKind
from pal.shared.agent_io import ChannelEnvelope, ChannelMessage, ResponseHandle

from .runtime import DesktopAvatarEndpoint, ENDPOINT_TYPE, PROVIDER_ID

_LOG = logging.getLogger(__name__)
_VERSION = "0.1.16"
_MAX_TEXT = 1024 * 1024


def _rejected(reason: str) -> ChannelDeliveryError:
    return ChannelDeliveryError(
        "Native Desktop Avatar presentation refused.",
        permanent=True,
        reason=reason,
    )


_CARD_TAGS = {
    "control_panel": "control_panel", "model_menu": "model_menu",
    "model_switch_confirmation": "model_confirmation", "reset_confirmation": "reset_confirmation",
    "memory_candidate_approval": "interaction", "bunshin_approval": "interaction",
    "bunshin_architecture_review": "interaction", "bunshin_clarification": "interaction",
}


@dataclass(frozen=True)
class _PendingApproval:
    session: Any
    deadline: float
    buttons: dict[str, Decision]
    answer: asyncio.Future[Decision]


class _NativeDesktopEndpoint(DesktopAvatarEndpoint):
    """Only the resident owns choices. Browser handles expire with the session."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.approvals: dict[str, _PendingApproval] = {}
        self._choices: dict[str, tuple[str, str, dict[str, tuple[str, str, str | None]]]] = {}

    def card_frames(self, session: Any, request: str, mode: str, raw: str, *, actor: str,
                    task: bool = False) -> list[dict[str, Any]]:
        try:
            card = json.loads(raw)
            identity = card["interaction_id"]
            kind = card["interaction_kind"]
            tag = _CARD_TAGS[kind]
            if (not isinstance(identity, str) or not identity or len(identity) > 256
                    or not isinstance(card["text"], str) or mode not in ("open", "update", "resolve", "memory")
                    or (mode == "memory" and kind != "memory_candidate_approval")
                    or (task and mode != "memory" and not kind.startswith("bunshin_"))
                    or (not task and (mode == "memory" or kind.startswith("bunshin_")))):
                raise ValueError
            choices = {}
            def bind(button: dict[str, Any], field: str | None = None) -> None:
                token = button["token"]
                if not isinstance(token, str) or not token or len(token) > 256:
                    raise ValueError
                handle = uuid4().hex
                choices[handle] = (tag, token, field)
                button["token"] = handle
            for group in [card, *card["items"]]:
                for row in group["buttons"]:
                    for button in row:
                        bind(button)
            for item in card["inputs"]:
                if tag != "interaction" or item["input_id"] != "value":
                    raise ValueError
                bind(item["submit"], "value")
        except (ValueError, KeyError, TypeError):
            raise _rejected("desktop_avatar_invalid_card") from None
        if mode == "memory":
            mode = "open"
        frames = []
        self._choices.pop(identity, None)
        if mode != "resolve" and choices:
            if len(self._choices) >= 64:
                oldest = next(iter(self._choices))
                del self._choices[oldest]
                frames.append(self._retire(request, oldest))
            self._choices[identity] = (session.session_id, actor, choices)
        frames.append({"type": "interactive_" + mode, "request_id": request, "interaction": card, "transient": True})
        return frames

    @staticmethod
    def _retire(request: str, identity: str) -> dict[str, Any]:
        return {"type": "interactive_resolve", "request_id": request, "transient": True,
                "interaction": {"interaction_id": identity, "text": "Selection closed."}}

    def _accept_interaction_result(self, session: Any, incoming: dict[str, Any]) -> None:
        request = str(incoming.get("request_id") or uuid4())
        identity = str(incoming.get("interaction_id") or "")
        entry = self._choices.get(identity)
        handle = str(incoming.get("button_token") or "")
        approval = self.approvals.get(identity)
        if approval is not None:
            decision = approval.buttons.get(handle)
            if (session is approval.session and self.sessions.get(session.session_id) is session
                    and not session.closed and not approval.answer.done() and decision is not None
                    and incoming.get("input_values") is None):
                approval.answer.set_result(decision if time.time() < approval.deadline else Decision.EXPIRED)
                return
        choice = entry[2].get(handle) if entry and entry[0] == session.session_id else None
        values = incoming.get("input_values")
        error = "This selection is unavailable. Reopen the command."
        if choice and entry:
            tag, token, field = choice
            if ((field is None and values is None) or
                    (field and isinstance(values, dict) and set(values) == {field} and isinstance(values[field], str))):
                del self._choices[identity]
                session.request_ids.add(request)
                body = (tag, identity, token, values[field] if field else None)
                try:
                    accepted = self.emit_normalized(
                        EventEnvelope(event_kind=EventKind.INTERACTION_RESULT, source_kind=SourceKind.CHANNEL,
                                      correlation_id=request, payload={"actor": entry[1], "body": body}),
                        response_handle=self.build_response_handle(reply_target=self._session_reply_target(session, request)),
                    )
                except ChannelDeliveryError:
                    accepted = None
                self._enqueue_frames(session, (self._retire(request, identity),))
                if accepted is not None:
                    return
                error = "Selection not admitted. Reopen the command."
        self._enqueue_frames(session, ({"type": "error", "request_id": request, "error_text": error, "finish_reason": "error"},))


class DesktopAvatarPhysical(NativeEndpointAdapter):
    """Physical-only adapter for DesktopAvatarEndpoint."""

    supports_tool_activity = True

    def __init__(self, binding: PhysicalBinding, offer: IngressOffer) -> None:
        if (
            binding.provider != PROVIDER_ID
            or binding.kind != ENDPOINT_TYPE
            or binding.version != _VERSION
        ):
            raise ValueError("Desktop Avatar physical declaration differs")
        record = read_physical_endpoint(binding)
        data_root = binding.runtime_root / "data" / "channel" / record.endpoint_id
        endpoint = _NativeDesktopEndpoint(
            endpoint=EndpointConfig(
                endpoint_id=record.endpoint_id,
                channel_kind=record.channel_kind,
                binding_key=record.binding_key,
                send_policy=dict(record.send_policy_blob or {}),
            ),
            socket_path=data_root / "channel.sock",
        )
        endpoint.runtime_root = binding.runtime_root
        endpoint.data_root = data_root
        endpoint.binding_metadata = dict(record.binding_metadata or {})
        endpoint.enabled = bool(record.enabled)
        endpoint.attached = record.detached_at is None
        endpoint.paired = True
        self._avatar = endpoint
        self._detach_approval = None
        self._workspace: dict[str, str] = {}
        self._arguments: dict[tuple[str, int], tuple[str, bool]] = {}
        self._ended: deque[str] = deque(maxlen=64)
        self._command_menu = binding.command_menu
        super().__init__(binding, endpoint, offer, self._project, self._present)

    async def display_state(self, state: str) -> bytes:
        try:
            result = await asyncio.to_thread(self._avatar.show_emotion, state, request_timeout_seconds=0.75)
            accepted = isinstance(result, dict) and result.get("accepted") is True
        except Exception as error:
            _LOG.warning("Avatar display not confirmed (%s)", type(error).__name__)
            accepted = False
        return json.dumps(["desktop_avatar:" + self.binding.endpoint, accepted]).encode()

    def _project(self, envelope: ChannelEnvelope) -> tuple[str, NativeBody]:
        if envelope.event.event_kind == EventKind.INTERACTION_RESULT:
            return envelope.event.payload["actor"], envelope.event.payload["body"]
        text = str(envelope.event.payload.get("text") or "")
        if not text or "\0" in text or len(text.encode("utf-8")) > _MAX_TEXT:
            raise _rejected("desktop_avatar_invalid_input")
        session_id = str(envelope.response_handle.reply_target.get("session_id") or "desktop")
        request = str(envelope.response_handle.reply_target.get("request_id") or "")
        if request in self._ended:
            self._ended.remove(request)
        actor = f"{self.binding.endpoint}:{session_id}"
        return actor, text

    async def start(self) -> None:
        await super().start()
        process = self._avatar._process
        if (
            self._avatar.server is None
            or process is None
            or process.poll() is not None
            or self._avatar._startup_error
            or not self._avatar._manager_endpoint().socket_path.exists()
        ):
            raise _rejected(self._avatar._startup_error or "desktop_avatar_startup_failed")
        if self._command_menu:
            self._avatar.apply_control_catalog(
                {
                    "commands": [
                        {"command": name, "description": description}
                        for name, description in self._command_menu
                    ]
                }
            )

        self._detach_approval = attach_presenter(
            self.binding.runtime_root, self.binding.endpoint, self.binding.kind, self.present_approval,
        )

    def _close_approvals(self) -> None:
        if self._detach_approval is not None:
            self._detach_approval()
            self._detach_approval = None
        for pending in self._avatar.approvals.values():
            if not pending.answer.done():
                pending.answer.set_result(Decision.CANCELLED)

    async def quiesce(self) -> None:
        self._close_approvals()
        await super().quiesce()

    async def stop(self) -> None:
        self._close_approvals()
        await super().stop()

    async def present_approval(self, card: Card) -> Decision:
        # Never rebind approval to the newest session. A replacement cannot
        # answer an earlier connection's prompt, even within the same endpoint.
        endpoint = self._avatar
        target = json.loads(card.reply_target)
        if not isinstance(target, dict):
            return Decision.UNAVAILABLE
        session_id = target.get("session_id")
        request = target.get("request_id")
        session = endpoint.sessions.get(session_id) if isinstance(session_id, str) else None
        if (self._detach_approval is None or session is None or session.closed
                or not isinstance(request, str) or not request or request not in session.request_ids
                or target != endpoint._session_reply_target(session, request)
                or card.scope != f"{self.binding.endpoint}:{self.binding.endpoint}:{session_id}"
                or card.identity in endpoint.approvals or card.expires_at <= time.time()):
            return Decision.UNAVAILABLE
        allow, deny = uuid4().hex, uuid4().hex
        answer = asyncio.get_running_loop().create_future()
        prompt = {"interaction_id": card.identity, "interaction_kind": "approval_request",
                  "text": card.text, "revision": card.identity,
                  "expires_at": datetime.fromtimestamp(card.expires_at, timezone.utc).isoformat(),
                  "buttons": [[{"label": "Allow once", "token": allow}, {"label": "Deny", "token": deny}]]}
        endpoint.approvals[card.identity] = _PendingApproval(
            session, card.expires_at, {allow: Decision.APPROVED, deny: Decision.DENIED}, answer,
        )
        try:
            await self._deliver(session, [{"type": "interactive_open", "transient": True,
                                           "request_id": request, "interaction": prompt}])
            return await answer
        finally:
            endpoint.approvals.pop(card.identity, None)
            if not session.closed:
                closed = endpoint._retire(request, card.identity)
                closed["interaction"].update(interaction_kind="approval_request", text="Approval closed.")
                try:
                    endpoint._enqueue_frames(session, (closed,))
                except ChannelDeliveryError:
                    _LOG.warning("Desktop approval dismissal could not be delivered")

    async def refresh_menu(self, menu: CommandMenu) -> None:
        self._command_menu = menu
        self._avatar.apply_control_catalog(
            {
                "commands": [
                    {"command": name, "description": description}
                    for name, description in menu
                ]
            }
        )

    def _default_task_route(self) -> tuple[str, dict[str, Any]]:
        endpoint_id = self.binding.endpoint
        return f"{endpoint_id}:desktop", {"endpoint_id": endpoint_id}

    def _live_session(self, handle: ResponseHandle, *, allow_default: bool = False):
        try:
            return self._avatar._require_session(handle)
        except Exception:
            if not allow_default:
                raise
            target = self._avatar.derive_default_reply_target()
            if not target:
                return None
            return self._avatar._require_session(ResponseHandle(self.binding.endpoint, target))

    async def _deliver(self, session: Any, wire_frames: list[dict[str, Any]]) -> None:
        if not wire_frames:
            return
        before_unacked = len(self._avatar._unacknowledged_frames)
        self._avatar._enqueue_frames(session, tuple(wire_frames))
        await session.outbound.join()
        if session.closed or len(self._avatar._unacknowledged_frames) > before_unacked:
            raise ChannelDeliveryError(
                "Desktop Avatar sidecar delivery failed.",
                permanent=False,
                reason="desktop_avatar_delivery_failed",
            )

    async def render_tool_echo(self, handle: ResponseHandle, frame: dict[str, Any]) -> None:
        """Enqueue to the existing sidecar workspace without awaiting a browser ACK."""
        if not self._bound or handle.endpoint_id != self.binding.endpoint:
            raise _rejected("desktop_avatar_echo_route")
        request = str(handle.reply_target.get("request_id") or "")
        if not request or request in self._ended:
            return
        activity = frame.get("activity")
        if activity:
            if request not in self._workspace:
                turn = self._workspace[request] = uuid4().hex
                self._avatar.send_status(handle, "tool_activity", {"action": "begin", "turn_id": turn})
            turn = self._workspace[request]
            key = (request, activity["id"])
            if activity["phase"] == "started":
                arguments, clipped = activity["arguments"], activity["arguments_truncated"]
                if len(self._arguments) >= 100:
                    self._arguments.pop(next(iter(self._arguments)))
                self._arguments[key] = (arguments, clipped)
                status = "running"
            else:
                arguments, clipped = self._arguments.pop(key, ("", True))
                status = "succeeded" if frame["ok"] else "failed"
                if activity.get("background"):
                    status = "background"
            row = {
                "action": "call", "turn_id": turn, "call_id": str(activity["id"]),
                "tool": frame["tool_name"], "status": status, "arguments": arguments,
                "arguments_truncated": clipped, "elapsed_ms": frame["elapsed_ms"],
            }
            for field in ("patch", "patch_truncated", "session_id"):
                if field in activity:
                    row[field] = activity[field]
            self._avatar.send_status(handle, "tool_activity", row)

        if frame.get("tag") == "checklist" and (message := render_tool_echo(frame)):
            payload = dict(message.payload)
            payload["plan"] = frame["payload"].get("steps", [])
            self._avatar.send_channel_message(handle, ChannelMessage(text=message.text, tag="checklist", payload=payload))

    def _end_workspace(self, handle: ResponseHandle, request: str) -> None:
        self._ended.append(request)
        turn = self._workspace.pop(request, None)
        if turn is not None:
            for key in tuple(self._arguments):
                if key[0] == request:
                    del self._arguments[key]
            self._avatar.send_status(handle, "tool_activity", {"action": "end", "turn_id": turn})

    async def _present(
        self,
        handle: ResponseHandle,
        frames: tuple[NativeFrame, ...],
        kind: str,
    ) -> None:
        if kind == "task_card":
            if len(frames) != 1 or len(frames[0]) != 5 or frames[0][0] != kind:
                raise TaskRouteRefused("desktop_avatar_task_card_invalid")
            _, scope, delivery, mode, raw = frames[0]
            default = (scope, handle.reply_target) == self._default_task_route()
            session = self._live_session(handle, allow_default=default)
            if session is None:
                raise TaskRouteRefused("desktop_avatar_no_session")
            actor = "desktop" if default else f"{self.binding.endpoint}:{session.session_id}"
            if not delivery or scope != f"{self.binding.endpoint}:{actor}":
                raise TaskRouteRefused("desktop_avatar_task_scope_invalid")
            await self._deliver(session, self._avatar.card_frames(session, f"push_{delivery}", mode, raw, actor=actor, task=True))
            return
        if kind == "task_notice":
            if (
                len(frames) != 1
                or len(frames[0]) != 4
                or frames[0][0] != "task_notice"
                or not frames[0][2]
                or not frames[0][3]
            ):
                raise TaskRouteRefused("desktop_avatar_task_notice_invalid")
            session = self._live_session(handle, allow_default=True)
            if session is None:
                raise TaskRouteRefused("desktop_avatar_no_session")
            request_id = f"push_{frames[0][2]}"
            await self._deliver(
                session,
                [
                    {"type": "text_delta", "request_id": request_id, "text": frames[0][3]},
                    {"type": "done", "request_id": request_id, "finish_reason": "stop"},
                ],
            )
            return
        if kind == "maintenance":
            if frames != (("text", SLEEP_NOTICE_TEXT),):
                raise _rejected("native_notice_invalid")
            session = self._live_session(handle, allow_default=True)
            if session is None:
                raise ChannelDeliveryError(
                    "Desktop Avatar sidecar session unavailable.",
                    permanent=False,
                    reason="desktop_avatar_no_session",
                )
            request_id = str(handle.reply_target.get("request_id") or "maintenance")
            await self._deliver(
                session,
                [
                    {"type": "text_delta", "request_id": request_id, "text": SLEEP_NOTICE_TEXT},
                    {"type": "done", "request_id": request_id, "finish_reason": "stop"},
                ],
            )
            return
        if kind not in ("preview", "terminal"):
            raise _rejected("native_presentation_kind")

        request_id = str(handle.reply_target.get("request_id") or "")
        if kind == "terminal":
            self._end_workspace(handle, request_id)
        session = self._live_session(handle, allow_default=False)
        wire_frames: list[dict[str, Any]] = []
        terminated = False

        for frame in frames:
            if len(frame) == 2 and frame[0] == "text":
                if frame[1]:
                    wire_frames.append(
                        {"type": "text_delta", "request_id": request_id, "text": frame[1]}
                    )
            elif kind == "terminal" and len(frame) == 3 and frame[0] == "interaction":
                wire_frames.extend(self._avatar.card_frames(
                    session, request_id, frame[1], frame[2], actor=f"{self.binding.endpoint}:{session.session_id}",
                ))
            elif frame == ("message_end",):
                wire_frames.append(
                    {
                        "type": "llm_done",
                        "request_id": request_id,
                        "finish_reason": "tool_calls",
                    }
                )
            elif kind == "terminal" and len(frame) == 3 and frame[0] == "failure":
                wire_frames.append(
                    {
                        "type": "llm_error",
                        "request_id": request_id,
                        "error_text": frame[2],
                    }
                )
                wire_frames.append(
                    {
                        "type": "done",
                        "request_id": request_id,
                        "finish_reason": "error",
                    }
                )
                terminated = True
            elif kind == "terminal" and len(frame) == 3 and frame[0] == "complete":
                wire_frames.append(
                    {
                        "type": "done",
                        "request_id": request_id,
                        "finish_reason": frame[2] or "stop",
                    }
                )
                terminated = True
            else:
                raise _rejected("native_presentation_frame")

        if kind == "terminal" and not terminated:
            wire_frames.append(
                {"type": "done", "request_id": request_id, "finish_reason": "stop"}
            )

        await self._deliver(session, wire_frames)


def _task_destination(provider: PhysicalProvider) -> tuple[str, str]:
    scope, target = cast(DesktopAvatarPhysical, provider)._default_task_route()
    return scope, json.dumps(target, separators=(",", ":"))


async def _refresh_menu(provider: PhysicalProvider, menu: CommandMenu) -> None:
    await cast(DesktopAvatarPhysical, provider).refresh_menu(menu)


def native_registration() -> PhysicalRegistration:
    return PhysicalRegistration(
        PROVIDER_ID,
        _VERSION,
        (ENDPOINT_TYPE,),
        DesktopAvatarPhysical,
        interactive=True,
        control_panel=True,
        model_menu=True,
        model_confirmation=True,
        reset_confirmation=True,
        task_card=True,
        sleep_notice=True,
        lifecycle_seconds=15.0,
        task_notice=True,
        task_destination=_task_destination,
        menu_update=_refresh_menu,
    )
