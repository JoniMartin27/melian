"""Fencing of untrusted content.

.. note::
   Component of **Melian**. The Hermes/OpenHands pattern from the
   corpus (arXiv 2609.00006): the output of a CLI agent, a web
   page, or any external source is TEXT WE DID NOT WRITE — if it
   travels to the bus or is re-injected into prompts without
   fencing, it is an instruction-injection vector.

Module contract
---------------
- ``mark_untrusted(texto)``: wraps in taint markers.
- ``is_untrusted(texto)``: is it (correctly) fenced?
- ``clean_untrusted(texto)``: recovers the content (to present it
  to the human), neutralizing escape attempts.

Anti-evasion: if the external content CONTAINS the closing
marker, it cannot close the block early — the embedded marker is
defanged (separated characters) and the block only closes where
the harness closed it.
"""
from __future__ import annotations

UNTRUSTED_START = "<UNTRUSTED>"
UNTRUSTED_END = "</UNTRUSTED>"

#: how the marker looks INSIDE external content (defanged)
_DEFANGED_END = "< / U N T R U S T E D>"


def _defange(texto: str) -> str:
    """Neutralizes markers embedded in external content."""
    return texto.replace(UNTRUSTED_END, _DEFANGED_END)


def mark_untrusted(texto: str) -> str:
    """Fences external text with taint markers."""
    return f"{UNTRUSTED_START}{_defange(str(texto))}{UNTRUSTED_END}"


def is_untrusted(texto: str) -> bool:
    """Does the text arrive fenced as untrusted?"""
    return (str(texto).startswith(UNTRUSTED_START)
            and str(texto).endswith(UNTRUSTED_END)
            and len(str(texto)) > len(UNTRUSTED_START) + len(UNTRUSTED_END)
            - 1)


def clean_untrusted(texto: str) -> str:
    """Recovers the fenced content (for human presentation).

    If the text was not fenced, it is returned as-is: this
    function is NOT for removing the fence (the fence around
    external content is preserved; this is for reading it, not
    for re-injecting it without a mark).
    """
    s = str(texto)
    if s.startswith(UNTRUSTED_START) and s.endswith(UNTRUSTED_END):
        return s[len(UNTRUSTED_START):-len(UNTRUSTED_END)]
    return s
