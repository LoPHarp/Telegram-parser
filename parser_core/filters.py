"""Free funnel stages, cheapest first. A stage returns a reason code to drop."""
from .config import BotConfig
from .i18n import tr
from .models import Group
from .state import State
from .text import count_links, count_phones, normalize, stem_pattern, text_hash


class Filters:
    def __init__(self, config: BotConfig, state: State):
        self.config = config
        self.state = state
        self.own_authors: set[str] = set()  # our Telegram bots: their cards are never read
        self.reload()

    def reload(self) -> None:
        """Call after the word lists in the config have changed."""
        self.keywords = stem_pattern(self.config.keywords, prefixes=True)
        self.ads = stem_pattern(self.config.ad_patterns)
        # «кот» must not ignore «котёл»
        self.stops = stem_pattern(self.config.stop_words, whole_up_to=3)

    def check(self, group: Group) -> tuple[str, str] | None:
        """None means the message goes on to the AI stages."""
        first, text = group.first, group.text
        if first.is_service or first.outgoing or first.author_id in self.own_authors:
            return "service", ""
        if first.author_is_bot and self.config.bot_check:
            return "service", ""
        if not text:
            return "no_text", ""
        if self.config.short_check and len(text) < self.config.min_length:
            return "too_short", ""
        if self.config.duplicate_check and self._is_duplicate(group):
            return "duplicate", ""
        if self.state.is_blocked(first.author_id):
            return "blacklist", ""
        if stop := self.stop_word(text):
            return "stop_word", stop
        if self.config.ad_check and (ad := self.ad_reason(text)):
            return "ad_pattern", ad
        if not self.has_keywords(text):
            return "no_keywords", ""
        return None

    def _is_duplicate(self, group: Group) -> bool:
        text = group.text
        # Short phrases are common, so only the same author's repeat counts.
        short = len(normalize(text)) < self.config.short_text_chars
        author = (group.first.author_id or "") if short else ""
        ttl = self.config.duplicate_hours * 3600
        owner = f"{group.first.chat_id}/{group.first.msg_id}"
        # each bot remembers its own: the same post may go to two bots
        digest = f"{self.config.id}:{text_hash(text, author)}"
        return self.state.is_duplicate(digest, group.first.date, ttl, owner)

    def stop_word(self, text: str) -> str:
        found = self.stops.search(normalize(text)) if self.stops else None
        return found.group(0) if found else ""

    def ad_reason(self, text: str) -> str:
        if self.ads and (found := self.ads.search(normalize(text))):
            return found.group(0)
        if count_links(text) >= self.config.max_links:
            return tr("много ссылок")
        if count_phones(text) >= self.config.max_phones:
            return tr("много телефонов")
        return ""

    def has_keywords(self, text: str) -> bool:
        if not self.config.keywords_enabled or self.keywords is None:
            return True
        return self.keywords.search(normalize(text)) is not None
