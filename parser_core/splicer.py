"""Glues consecutive messages of one author into one."""
from .models import Group, Message


class Splicer:
    def __init__(self, quiet_seconds: int = 25, max_seconds: int = 300,
                 max_messages: int | None = None):
        self.quiet = quiet_seconds
        self.max_messages = max_messages
        self.max = max_seconds
        self._pending: dict[tuple, Group] = {}

    def add(self, msg: Message) -> list[Group]:
        """Feed one message, get back the groups that are now complete."""
        done = self.flush_due(msg.date)
        # Nothing to glue: no known author, or a message the funnel drops anyway.
        if msg.author_id is None or msg.is_service or msg.author_is_bot or msg.outgoing:
            done.append(Group([msg]))
            return done
        key = (msg.chat_id, msg.topic_id, msg.author_id)  # topics are separate talks
        group = self._pending.get(key)
        if group and msg.date - group.first.date > self.max:
            done.append(self._pending.pop(key))
            group = None
        if group:
            group.add(msg, self.max_messages)
        else:
            self._pending[key] = Group([msg])
        return done

    def flush_due(self, now: int) -> list[Group]:
        due = [k for k, g in self._pending.items() if now - g.last_date >= self.quiet]
        # An album shares grouped_id and arrives at once, so the quiet window covers it.
        return [self._pending.pop(k) for k in due]

    def flush_all(self) -> list[Group]:
        groups, self._pending = list(self._pending.values()), {}
        return groups
