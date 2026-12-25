"""The second converter: when docpdf tries it, and when it keeps its PDF.

LibreOffice always goes first. When its PDF doesn't have the page count Word stored, f-office gets a try, if the
document suits it. Its PDF is kept only when it has the right count and is worse in nothing docpdf can see. Whenever
that's in doubt, LibreOffice's PDF stays.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import List, Optional

from .checks import fonts_in_pdf
from .links import lost_links, read_links

LONGEST = 60  # seconds. f-office needs one or two; LibreOffice's PDF is there already
PAGES = "the page count differs"


def why_unsuited(suffix: str, first, content) -> Optional[str]:
    """Why f-office shouldn't get this document. first is LibreOffice's result, content what the document holds."""
    if suffix.lower() != ".docx":
        return f"docpdf hasn't tested f-office with {suffix} files"
    if not first.text_checked or first.images_expected is None:
        return "docpdf couldn't check the document's text and pictures"
    changes = first.tracked_changes
    if changes is None or any(changes[kind] for kind in ("inserted", "deleted", "moved", "formatting")):
        return "the document has tracked changes"
    if content.other_scripts is not False:
        return "the document has letters that f-office doesn't draw reliably"
    if content.shares_numbering:
        return "f-office numbers a list in one of the document's text boxes wrong"
    return None


def why_refused(first, second, first_pdf: Path, second_pdf: Path) -> Optional[str]:
    """Why f-office's PDF isn't kept, or None when it is. Both results are checked ones."""
    if second.pages != first.expected_pages:
        return f"its PDF has {second.pages} page{'s' if second.pages != 1 else ''}, which isn't the stored count either"
    if not second.text_checked or second.images_in_pdf is None or not second.hidden_text_checked:
        return "docpdf couldn't check its PDF"
    if _more(second.hidden_text, first.hidden_text):
        return "some text can't be seen in its PDF"
    if _more(second.missing_text, first.missing_text) or _more(second.unsure_text, first.unsure_text):
        return "text is missing from its PDF"
    # More than the document has says nothing: LibreOffice also turns some drawn shapes into pictures.
    if second.images_in_pdf < min(first.images_in_pdf, first.images_expected):
        return "its PDF has fewer pictures"
    new = [p for p in second.problems if p not in first.problems and p != "fonts were swapped"]
    if new:
        return new[0]
    try:
        lost = lost_links(read_links(first_pdf), read_links(second_pdf))
    except Exception:  # pypdf raises many types for odd files
        return "docpdf couldn't compare the links in the two PDFs"
    if lost:
        return f"its PDF has fewer {' and '.join(lost)}"
    # A swapped font is no reason by itself: LibreOffice mostly lacks the same one. Where it has the font, it wins.
    if second.unexpected_fonts:
        close = {pair["requested"] for pair in second.stand_ins}
        had = fonts_in_pdf(first_pdf, [font for font in second.fonts_not_in_pdf if font not in close])
        if had:
            return f"LibreOffice's PDF has the right font, {had[0]}, and f-office's hasn't"
    return None


def _more(these: List[str], than: List[str]) -> bool:
    """Whether a passage is in the first list more often than in the second. Their lengths alone would hide a trade."""
    return bool(Counter(these) - Counter(than))
