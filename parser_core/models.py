import json
from dataclasses import asdict, dataclass, field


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
    topic_id: int | None = None  # in a group with topics: which topic


@dataclass
class Attachment:
    """A picture, an animation or a file to send above the card."""

    kind: str  # "photo", "gif" or "file"
    data: bytes
    name: str = ""


@dataclass
class Group:
    """One or several messages of one author glued together."""

    messages: list[Message] = field(default_factory=list)
    more: bool = False  # the author wrote more than fits: the card ends with «…»
    skipped: list[int] = field(default_factory=list)  # ids of those just left out; not kept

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
    def shown(self) -> str:
        """The text for the card."""
        return f"{self.text}\n…" if self.more else self.text

    def add(self, message: Message, limit: int | None = None) -> bool:
        """Glues one more message, if there is room. An album counts as one message."""
        same_album = message.grouped_id is not None and any(
            m.grouped_id == message.grouped_id for m in self.messages)
        size = len({m.grouped_id or -m.msg_id for m in self.messages})
        if same_album or not self.more and (limit is None or size < limit):
            self.messages.append(message)
            return True
        self.more = True
        self.skipped.append(message.msg_id)
        return False

    @property
    def msg_ids(self) -> list[int]:
        return [m.msg_id for m in self.messages]

    def pack(self) -> str:
        messages = [asdict(m) for m in self.messages]
        return json.dumps({"messages": messages, "more": True} if self.more else messages,
                          ensure_ascii=False)

    @classmethod
    def unpack(cls, payload: str) -> "Group":
        data = json.loads(payload)  # a list of messages, or a dict if there were more
        more = isinstance(data, dict)
        return cls([Message(**m) for m in (data["messages"] if more else data)], more)
