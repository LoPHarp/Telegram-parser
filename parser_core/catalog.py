"""The lists of models as the companies give them now, kept in models.json near the settings.

A new model appears in the program without updating the program itself.
"""
import json
import logging
import time
from pathlib import Path

from .clients import Found
from .providers import COMPANIES, DEFAULT_PRICES, full, split

log = logging.getLogger(__name__)
FRESH = 86400  # seconds: an older list is asked again when the user opens it
ROUTER_NAMES = {"openai": "openai/", "google": "google/", "xai": "x-ai/"}


class Catalog:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else None
        self._lists: dict[str, dict] = {}  # company -> {"checked": time, "models": {id: prices}}
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._lists = {c: {"checked": float(v["checked"]), "models": dict(v["models"])}
                               for c, v in data.items() if c in COMPANIES}
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                log.warning("the saved lists of models are damaged, they will be asked again")

    def stale(self, company: str, now: float | None = None) -> bool:
        checked = self._lists.get(company, {}).get("checked", 0)
        return not 0 <= (now or time.time()) - checked < FRESH

    def put(self, company: str, found: list[Found]) -> None:
        if not found:  # rather an old list than an empty one
            return
        self._lists[company] = {"checked": time.time(),
                                "models": {full(company, f.name): f.prices for f in found}}
        if self.path:
            try:
                self.path.write_text(json.dumps(self._lists, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
            except OSError:
                log.exception("the lists of models were not saved")

    def models(self, company: str) -> list[str]:
        """The company's own list, or what the program knows until it is asked."""
        if company in self._lists:
            return list(self._lists[company]["models"])
        return [m for m in DEFAULT_PRICES if split(m)[0] == company]

    def prices(self) -> dict[str, dict]:
        """What the lists say about prices, by the model's full name.

        Most companies do not tell their prices there; OpenRouter sells the same models at the
        same price and does. Claude's prices are built in: they also have the cache writes.
        """
        result = {}
        router = self._lists.get("openrouter", {}).get("models", {})
        for company in COMPANIES:
            for model in self.models(company):
                own = self._lists.get(company, {}).get("models", {}).get(model)
                if own is None and company in ROUTER_NAMES:
                    own = router.get(f"openrouter:{ROUTER_NAMES[company]}{split(model)[1]}")
                elif own is None and company == "anthropic" and model not in DEFAULT_PRICES:
                    own = router.get(f"openrouter:anthropic/{_dotted(model)}")
                if own:
                    result[model] = dict(own)
        return result


def _dotted(model: str) -> str:
    """claude-sonnet-5-6 is anthropic/claude-sonnet-5.6 there."""
    head, dash, last = model.rpartition("-")
    return f"{head}.{last}" if dash and last.isdigit() and head[-1:].isdigit() else model
