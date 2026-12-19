"""Progressively enhanced, offline navigation markup for dashboard sections."""

import html


def tab_bar(group: str, label: str, tabs: tuple[tuple[str, str], ...]) -> str:
    """Keep navigation labels separate from the unchanged report headings."""
    links = "".join(
        f'<a id="tab-{html.escape(target)}" href="#{html.escape(target)}">'
        f"{html.escape(title)}</a>"
        for target, title in tabs
    )
    return (
        f'<div id="{html.escape(group)}-tabs" class="dashboard-tabbar" data-tab-list="{html.escape(group)}" '
        f'aria-label="{html.escape(label)}">{links}</div>'
    )
