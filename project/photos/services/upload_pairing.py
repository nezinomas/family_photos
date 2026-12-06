"""Files dropped on the upload page together become photos by their names:
`<name>_front.jpg` and `<name>_back.jpg` are one photo's two sides, a file with
neither word a front alone. Case, the extension and a `-` or space in place of
`_` (a dot too) do not matter, so the scanner's `0401_front.jpg` pairs too.

static/js/upload_drop.js shows the same pairing, by SIDE_PATTERN, before the
files are sent; this one decides.
"""

import re
import unicodedata
from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

# the side word after a separator, or the whole stem ("front.jpg"); never inside
# a word, so "backyard.jpg" is a front. Group 1 is the shared name, group 2 the
# side; the upload page hands the same pattern to upload_drop.js.
SIDE_PATTERN = r"^(?:(.*?)[ ._-]+)?(front|back)$"
SIDE = re.compile(SIDE_PATTERN, re.IGNORECASE)

NO_FRONT = _(
    "There is no front for this back. Name the front the same, ending in _front."
)
SAME_SIDE_TWICE = _("Several files are the same photo's front or back.")


@dataclass
class FilePairing:
    names: list[str]

    @classmethod
    def run(cls, names: list[str]) -> tuple[list[dict[str, int]], dict[int, str]]:
        """The photos in name order, and an error for each file that makes none."""
        return cls(names)._pair()

    def _pair(self) -> tuple[list[dict[str, int]], dict[int, str]]:
        sides: dict[str, dict[str, list[int]]] = {}
        for index, name in enumerate(self.names):
            key, side = _side(name)
            sides.setdefault(key, {"front": [], "back": []})[side].append(index)

        pairs, errors = [], {}
        for key in sorted(sides):
            fronts, backs = sides[key]["front"], sides[key]["back"]
            if len(fronts) > 1 or len(backs) > 1:
                errors.update(dict.fromkeys(fronts + backs, SAME_SIDE_TWICE))
            elif not fronts:
                errors[backs[0]] = NO_FRONT
            else:
                # one photo: the index of each side it has among the files sent
                pairs.append(
                    {"front": fronts[0]} | ({"back": backs[0]} if backs else {})
                )
        return pairs, errors


def _side(name: str) -> tuple[str, str]:
    """The name shared by a photo's sides, and which side this file is."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    stem = unicodedata.normalize("NFC", stem).casefold()
    if match := SIDE.match(stem):
        return match[1] or "", match[2]
    return stem, "front"
