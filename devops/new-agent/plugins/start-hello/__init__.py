"""Telegram's Start button sends "/start", and Hermes drops it without a reply.

For a new owner that is the very first thing they do, so a private "/start" becomes a hello.
"""

HELLO = "Hello! I just opened this chat."


def on_message(event=None, **_kwargs):
    source = getattr(event, "source", None)
    platform = getattr(source, "platform", None)
    if getattr(platform, "value", platform) != "telegram" or getattr(source, "chat_type", None) != "dm":
        return None
    words = (getattr(event, "text", None) or "").split()
    if words and words[0].split("@")[0].lower() == "/start":
        return {"action": "rewrite", "text": HELLO}
    return None


def register(ctx):
    ctx.register_hook("pre_gateway_dispatch", on_message)
