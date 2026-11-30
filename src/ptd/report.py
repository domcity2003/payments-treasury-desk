"""Render README.md from README.template.md using only numbers from results/headline.json."""
from __future__ import annotations
from jinja2 import Environment, StrictUndefined
from .common import ROOT


def money(x) -> str:
    return f"${x:,.0f}"


def render(h: dict) -> None:
    tpl = ROOT / "README.template.md"
    if not tpl.exists():
        return
    env = Environment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.filters["money"] = money
    env.filters["k"] = lambda x: f"${x / 1000:,.0f}k"
    env.filters["m"] = lambda x: f"${x / 1e6:,.2f}M"
    env.filters["b"] = lambda x: f"${x / 1e3:,.1f}B"     # input in $ millions
    env.filters["n"] = lambda x: f"{x:,}"
    (ROOT / "README.md").write_text(env.from_string(tpl.read_text(encoding="utf-8")).render(h=h, **h), encoding="utf-8")
