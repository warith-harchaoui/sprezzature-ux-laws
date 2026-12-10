"""
Selective attention accepts the second channels its own message names.

The finding says "icon, status word, aria-label", and the check read only the
span's own direct text: an ``aria-label="Error"`` or a visually hidden
``<span class="sr-only">Error</span>`` inside the coloured dot was reported as
colour alone.
"""

from __future__ import annotations

import pytest

from sprezzature_ux_laws import audit_html


@pytest.mark.parametrize(
    "html",
    [
        '<span class="text-red-600" aria-label="Error">●</span>',
        '<span class="text-red-600">●<span class="sr-only">Error</span></span>',
        '<span class="text-green-600" title="Saved">●</span>',
    ],
)
def test_selective_attention_accepts_a_named_status(html: str) -> None:
    assert not audit_html(html, {"selective-attention"}), html


def test_selective_attention_still_flags_a_bare_dot() -> None:
    assert audit_html('<span class="text-red-600">●</span>', {"selective-attention"})
