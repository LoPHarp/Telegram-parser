"""Free funnel stages, cheapest first. A stage returns a reason code to drop."""
from .config import Config
from .models import Group
from .state import State
from .text import count_links, count_phones, normalize, stem_pattern, text_hash


class Filters:
    def __init__(self, config: Config, state: State):
        self.config = config
        self.state = state
        self.keywords = stem_pattern(config.keywords, prefixes=True)
        self.ads = stem_pattern(config.ad_patterns)

    def check(self, group: Group) -> tuple[str, str] | None:
        """None means the message goes on to the AI stages."""
        first, text = group.first, group.text
        if first.is_service or first.author_is_bot or first.outgoing:
            return "service", ""
        if not text:
            return "no_text", ""
        if len(text) < self.config.min_length:
            return "too_short", ""
        if self._is_duplicate(group):
            return "duplicate", ""
        if self.state.is_blocked(first.author_id):
            return "blacklist", ""
        if ad := self.ad_reason(text):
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
        return self.state.is_duplicate(text_hash(text, author), group.first.date, ttl)

    def ad_reason(self, text: str) -> str:
        if self.ads and (found := self.ads.search(normalize(text))):
            return found.group(0)
        if count_links(text) >= self.config.max_links:
            return "много ссылок"
        if count_phones(text) >= self.config.max_phones:
            return "много телефонов"
        return ""

    def has_keywords(self, text: str) -> bool:
        if not self.config.keywords_enabled or self.keywords is None:
            return True
        return self.keywords.search(normalize(text)) is not None
