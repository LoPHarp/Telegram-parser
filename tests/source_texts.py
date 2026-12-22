"""Finds every text of the program that has to be translated: tr(…), N_(…) and plural(…)."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def source_texts() -> dict[str, str]:
    """The Russian text -> where it is first used."""
    found: dict[str, str] = {}
    for path in sorted((ROOT / "app").rglob("*.py")) + sorted((ROOT / "parser_core").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            texts = [a.value for a in node.args
                     if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if node.func.id == "plural" and len(texts) == 3:
                texts = ["|".join(texts)]
            elif node.func.id in ("tr", "N_", "every"):
                texts = texts[:1]
            else:
                continue
            for text in texts:
                found.setdefault(text, f"{path.relative_to(ROOT)}:{node.lineno}")
    return found
