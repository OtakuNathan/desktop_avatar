import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from pal.channel.native_physical_provider import PhysicalBinding
from pal.shared.agent_io import ResponseHandle
from server.native_physical import DesktopAvatarPhysical, native_registration
from server.sidecar import AvatarWebSocketServer


@pytest.mark.parametrize("kind,tag", [
    ("control_panel", "control_panel"), ("model_menu", "model_menu"),
    ("reset_confirmation", "reset_confirmation"), ("model_switch_confirmation", "model_confirmation"),
    ("memory_candidate_approval", "interaction"), ("bunshin_approval", "interaction"),
    ("bunshin_clarification", "interaction"),
])
def test_native_choice_is_scoped_and_single_use(tmp_path, kind, tag):
    registration = native_registration()
    assert registration.control_panel and registration.interactive and registration.task_card

    async def run():
        offered = []
        binding = PhysicalBinding(tmp_path, "desktop", "desktop_avatar", "desktop_avatar", "0.1.16", "test")
        with patch("server.native_physical.read_physical_endpoint", return_value=SimpleNamespace(
            endpoint_id="desktop", channel_kind="desktop_avatar", send_policy_blob={}, binding_key="socket",
            binding_metadata={}, enabled=True, detached_at=None,
        )):
            provider = DesktopAvatarPhysical(binding, lambda *args: offered.append(args) or True)
        provider._bound = True
        endpoint = provider._avatar
        endpoint.offer_ingress = provider._ingress
        endpoint.physical_ingress_only = True
        session = SimpleNamespace(session_id="s", outbound=asyncio.Queue(), closed=False, request_ids=set())
        endpoint.sessions["s"] = session
        deliver = AsyncMock()
        provider._deliver = deliver
        handle = ResponseHandle("desktop", {"session_id": "s", "request_id": "r"})
        card = dict(interaction_id="id", interaction_kind=kind, revision="one", text="Choose",
                    inputs=[], items=[], buttons=[[dict(label="Select", token="private-token")]])
        if kind.startswith("bunshin_"):
            await provider.render(handle, (("task_card","desktop:desktop:s","delivery","open",json.dumps(card)),), "task_card")
        else:
            await provider.render(handle, (("interaction","open",json.dumps(card)),("complete","control","stop")), "terminal")
        frame = deliver.await_args.args[1][0]
        assert frame["type"] == "interactive_open" and AvatarWebSocketServer._is_transient_reply(frame)
        button = frame["interaction"]["buttons"][0][0]
        assert button["token"] != "private-token"
        incoming = dict(request_id="pick", interaction_id="id", button_token=button["token"])
        endpoint._accept_interaction_result(SimpleNamespace(session_id="wrong", outbound=asyncio.Queue()), incoming)
        endpoint._accept_interaction_result(session, dict(incoming, input_values={"value": "unexpected"}))
        assert not offered
        endpoint._accept_interaction_result(session, incoming)
        endpoint._accept_interaction_result(session, incoming)
        assert len(offered) == 1
        assert offered[0][1:] == ("desktop:s", (tag, "id", "private-token", None))
        assert offered[0][0].response_handle.reply_target["request_id"] == "pick"
        if kind in ("memory_candidate_approval", "bunshin_clarification"):
            card.update(buttons=[], inputs=[dict(input_id="value", label="Edit", value="draft",
                                                 multiline=True, submit=dict(label="Save", token="edit"))])
            if kind == "bunshin_clarification":
                await provider.render(handle, (("task_card", "desktop:desktop:s", "delivery", "open", json.dumps(card)),), "task_card")
            else:
                await provider.render(handle, (("interaction", "update", json.dumps(card)),), "terminal")
            edit = deliver.await_args.args[1][0]["interaction"]["inputs"][0]["submit"]
            original = "  first line\nnext line  "
            endpoint._accept_interaction_result(session, dict(incoming, button_token=edit["token"], request_id="edit",
                                                               input_values={"value": original}))
            assert offered[-1][2] == ("interaction", "id", "edit", original)

    asyncio.run(run())


def test_execution_approval_is_bound_to_live_request_and_closes_on_retirement(tmp_path):
    import time
    from pal.execution.native_approval import Card, Decision

    async def run():
        binding = PhysicalBinding(tmp_path, "desktop", "desktop_avatar", "desktop_avatar", "0.1.16", "test")
        with patch("server.native_physical.read_physical_endpoint", return_value=SimpleNamespace(
            endpoint_id="desktop", channel_kind="desktop_avatar", send_policy_blob={}, binding_key="socket",
            binding_metadata={}, enabled=True, detached_at=None,
        )):
            provider = DesktopAvatarPhysical(binding, lambda *args: False)
        provider._detach_approval = lambda: None
        provider._deliver = AsyncMock()
        endpoint = provider._avatar
        session = SimpleNamespace(session_id="s", outbound=asyncio.Queue(), closed=False, request_ids={"r"})
        endpoint.sessions["s"] = session
        target = json.dumps(endpoint._session_reply_target(session, "r"))
        card = Card("approval", "desktop:desktop:s", target, "Review", time.time() + 30)
        task = asyncio.create_task(provider.present_approval(card))
        await asyncio.sleep(0)
        frame = provider._deliver.await_args.args[1][0]
        token = frame["interaction"]["buttons"][0][0]["token"]
        incoming = dict(request_id="pick", interaction_id="approval", button_token=token)
        endpoint._accept_interaction_result(SimpleNamespace(session_id="wrong", outbound=asyncio.Queue()), incoming)
        assert not endpoint.approvals["approval"].answer.done()
        endpoint._accept_interaction_result(session, incoming)
        assert await task == Decision.APPROVED
        assert not endpoint.approvals
        task = asyncio.create_task(provider.present_approval(card))
        await asyncio.sleep(0)
        endpoint._accept_interaction_result(session, incoming)
        provider._close_approvals()
        assert await task == Decision.CANCELLED
        assert await provider.present_approval(card) == Decision.UNAVAILABLE

    asyncio.run(run())
