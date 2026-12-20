"""Detach and reload the emotion renderer independently of the channel."""
import json

from pal.plugins.sidecar import Plugin
from pal.plugins_builtin.emotion_contract import TOPIC
from desktop_avatar_emotion_introspection import ALIASES, SUPPORTED_EMOTIONS


def build():
    plugin = Plugin("desktop_avatar_emotion")
    plugin.peers.required.add("avatar.display.v1")

    async def show(_caller, payload):
        emotion = json.loads(payload)
        receipt = {"accepted": [], "failures": [], "skipped": []}
        if isinstance(emotion, str) and emotion in SUPPORTED_EMOTIONS:
            state = ALIASES.get(emotion, emotion)
            results = json.loads(await plugin.peers.call("avatar.display.v1", json.dumps(state).encode()))
            if not isinstance(results, list) or not results:
                raise ValueError("Missing avatar display receipt")
            for name, accepted in results:
                if not isinstance(name, str) or not name.startswith("desktop_avatar:") or type(accepted) is not bool:
                    raise ValueError("Invalid avatar display receipt")
                receipt["accepted" if accepted else "failures"].append(name)
        else:
            receipt["skipped"].append("desktop_avatar")
        return json.dumps(receipt).encode()

    plugin.peers.services[TOPIC] = show
    return plugin


if __name__ == "__main__":
    build().run()
