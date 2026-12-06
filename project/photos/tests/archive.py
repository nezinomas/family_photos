"""Builds a small scanner archive (manifest.csv, photos/, enhanced/, raw/) in a folder.

The enhanced/ copies differ in colour from photos/, so a test can tell which one
the import took.
"""

import csv
import random
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

# the moment a test's import runs: its clock
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

FIELDS = [
    "id",
    "batch",
    "batch_type",
    "front",
    "back",
    "status",
    "front_dpi",
    "back_dpi",
    "width_cm",
    "height_cm",
    "skew_deg",
    "scanned_at",
    "year",
    "notes",
]


def image(path: Path, size=(2400, 1600), colour="gray") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)


def enhanced(root: Path, relative: str, colour="white") -> Path:
    """Write the enhanced copy of the manifest's photos/<name> file."""
    path = root / "enhanced" / Path(relative).name
    image(path, colour=colour)
    return path


def row(number: int, batch: int = 1, **overrides) -> dict:
    name = f"{number:04d}"
    values = {
        "id": name,
        "batch": batch,
        "batch_type": "with backs",
        "front": f"photos/{name}_front.jpg",
        "back": f"photos/{name}_back.jpg",
        "status": "ok",
        "front_dpi": 600,
        "back_dpi": 400,
        "width_cm": 10.2,
        "height_cm": 6.8,
        "skew_deg": 0.4,
        "scanned_at": "2026-12-01T18:30:00",
        "year": "",
        "notes": "",
    }
    return values | overrides


def build(root: Path, rows: list[dict], images: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "manifest.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    if images:
        for r in rows:
            for side in ("front", "back"):
                if r[side]:
                    image(root / r[side])
                    enhanced(root, r[side])
        for batch in {r["batch"] for r in rows}:
            for side in ("front", "back"):
                image(root / "raw" / f"batch_{int(batch):04d}" / f"{side}_preview.jpg")

    return root


def scene(path: Path, seed: int, scale: float = 1.0, size=(1200, 800)) -> Path:
    """A made-up picture of grey blocks, the same for the same seed; scale < 1
    writes a smaller, recompressed copy of it, as a second scan or a phone shot."""
    blocks = Image.new("L", (12, 8))
    blocks.putdata(random.Random(seed).choices(range(256), k=12 * 8))
    picture = blocks.resize(size, Image.Resampling.BICUBIC).convert("RGB")
    if scale != 1.0:
        picture = picture.resize(
            (round(size[0] * scale), round(size[1] * scale)), Image.Resampling.LANCZOS
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    picture.save(path, "JPEG", quality=80)
    return path
