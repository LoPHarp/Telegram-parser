from parser_core.models import Group, Message


def msg(text="", msg_id=1, date=1000, author="user1", chat=10, **extra) -> Message:
    return Message(chat_id=chat, chat_title="Чат", msg_id=msg_id, date=date,
                   author_id=author, author_name="Имя", text=text, **extra)


def group(text="", **extra) -> Group:
    return Group([msg(text, **extra)])
