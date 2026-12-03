from dataclasses import dataclass, field


@dataclass
class Message:
    chat_id: int
    chat_title: str
    msg_id: int
    date: int  # unix time
    author_id: str | None
    author_name: str
    text: str = ""
    has_media: bool = False
    grouped_id: int | None = None
    is_service: bool = False
    author_is_bot: bool = False
    outgoing: bool = False
    chat_type: str = ""
    chat_username: str = ""  # public chats only
    author_username: str = ""


@dataclass
class Group:
    """One or several messages of one author glued together."""

    messages: list[Message] = field(default_factory=list)

    @property
    def first(self) -> Message:
        return self.messages[0]

    @property
    def last_date(self) -> int:
        return self.messages[-1].date

    @property
    def text(self) -> str:
        return "\n".join(m.text.strip() for m in self.messages if m.text.strip())

    @property
    def msg_ids(self) -> list[int]:
        return [m.msg_id for m in self.messages]
