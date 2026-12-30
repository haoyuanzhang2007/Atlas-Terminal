"""Install the command shortcuts for the owner of the bound Telegram forum."""

import httpx

from .integrations import TelegramSender
from .x_stream import secret

COMMANDS = {
    "alert": "设置一次性价格预警 · 在 #general 输入合约和目标价",
    "ai": "询问行情，或在 #general 用自然语言设置价格预警",
    "model": "查看或切换当前话题的行情 AI 模型",
    "effort": "查看或切换当前话题的思考水平",
}


def configure(sender, chat):
    if not sender.call("getChat", {"chat_id": chat}).get("is_forum"):
        raise ValueError("目标聊天需要是话题群")
    members = sender.call("getChatAdministrators", {"chat_id": chat})
    owner = next(m["user"] for m in members if m["status"] == "creator")
    scope = {"type": "chat_member", "chat_id": chat, "user_id": owner["id"]}
    for lang in dict.fromkeys(
        ("", "zh", "en", (owner.get("language_code") or "").split("-")[0])
    ):
        params = {"scope": scope, "language_code": lang}
        current = sender.call("getMyCommands", params)
        if lang and not current:
            continue  # Telegram falls back to our language-neutral member list.
        extras = current
        if not lang and not current:
            for parent in (
                {"type": "chat_administrators", "chat_id": chat},
                {"type": "chat", "chat_id": chat},
                {"type": "all_chat_administrators"},
                {"type": "all_group_chats"},
                {"type": "default"},
            ):
                extras = sender.call("getMyCommands", {"scope": parent})
                if extras:
                    break
        desired = [
            {"command": name, "description": label} for name, label in COMMANDS.items()
        ]
        desired.extend(c for c in extras if c["command"] not in COMMANDS)
        if current != desired:
            sender.call("setMyCommands", {**params, "commands": desired})
        if sender.call("getMyCommands", params) != desired:
            raise RuntimeError("Telegram 快捷指令回读不一致")


def main():
    chat = secret("telegram_chat")
    with httpx.Client() as client:
        configure(TelegramSender(secret("telegram_token"), chat, client), chat)
    print("已核对群主的 Telegram 指令：" + " ".join("/" + name for name in COMMANDS))


if __name__ == "__main__":
    main()
