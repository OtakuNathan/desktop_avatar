"""One isolated attachment owns the desktop sessions and their state RPC."""
import asyncio
import json

from pal.channel.native_installed_provider import visit_channels
from pal.channel.sidecar import run


async def display(_caller: str, wire: bytes) -> bytes:
    state = json.loads(wire)
    if not isinstance(state, str) or not 0 < len(state) <= 64:
        raise ValueError("Invalid display state")

    async def push(physical) -> bytes:
        return await physical.display_state(state)

    reports = [json.loads(result) for result in await visit_channels(push)]
    if not reports:
        raise LookupError("No desktop sessions")
    return json.dumps(reports).encode()


if __name__ == "__main__":
    run("desktop_avatar", __file__, services={"avatar.display.v1": display})
