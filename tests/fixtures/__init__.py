"""Deterministic synthetic vehicle damage image fixtures for ClaimSense AI tests.

Used when external research datasets (datasets/CarDD_300) are not present locally,
such as in clean Git clones. Note that while these procedural images satisfy
validate_vehicle_image() (continuous tone gradient + surface grain -> validated_photo),
high-precision YOLO weights trained on real photography (YOLOv8s-CarDD) may report
0 bounding boxes on procedural scenes; tests asserting positive YOLO detections check
has_real_cardd_sample_image() before asserting detection counts >= 1.
"""

from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


FIXTURES_DIR = Path(__file__).resolve().parent
SAMPLE_SYNTHETIC_IMAGE = FIXTURES_DIR / "synthetic_vehicle_damage.jpg"
SAMPLE_SYNTHETIC_IMAGE_ALT = FIXTURES_DIR / "synthetic_vehicle_damage_alt.jpg"


def generate_synthetic_vehicle_damage_image(
    output_path: Path,
    seed: int = 42,
    size: Tuple[int, int] = (640, 480),
) -> Path:
    """Generates a deterministic, independently synthesized vehicle damage JPEG image."""
    w, h = size
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]

    # Metallic panel tone gradient + ground contrast + subtle camera grain
    base = np.zeros((h, w, 3), dtype=np.float32)
    phase = 0.0 if seed == 42 else 0.5
    base[..., 0] = 85 + 65 * np.sin(y / 140.0 + phase) + 25 * np.cos(x / 180.0)
    base[..., 1] = 95 + 65 * np.sin(y / 140.0 + 0.2 + phase) + 20 * np.cos(x / 180.0)
    base[..., 2] = 110 + 70 * np.sin(y / 140.0 + 0.4 + phase) + 20 * np.cos(x / 180.0)

    ground_mask = y > int(h * 0.73)
    base[ground_mask, 0] = 55 + 12 * np.sin(x[ground_mask] / 25.0)
    base[ground_mask, 1] = 57 + 12 * np.sin(x[ground_mask] / 25.0)
    base[ground_mask, 2] = 60 + 12 * np.sin(x[ground_mask] / 25.0)

    base += rng.normal(0, 6.5, size=base.shape)
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)

    # Shaded body contour, windshield shatter web, dented bumper, scratches, cracked tail lamp
    draw.rounded_rectangle([60, 110, 580, 355], radius=36, fill=(130, 142, 158), outline=(45, 50, 58), width=4)
    draw.polygon([(130, 120), (510, 120), (545, 210), (95, 210)], fill=(38, 44, 52), outline=(25, 28, 32))

    cx, cy = 320, 165
    for angle in np.linspace(0, 2 * np.pi, 28, endpoint=False):
        r_end = int(40 + (angle * 17) % 55)
        ex = int(cx + r_end * np.cos(angle))
        ey = int(cy + r_end * 0.55 * np.sin(angle))
        draw.line([(cx, cy), (ex, ey)], fill=(230, 238, 245), width=2)
    for rad in (14, 28, 44):
        draw.ellipse([cx - rad, cy - int(rad * 0.6), cx + rad, cy + int(rad * 0.6)], outline=(205, 218, 230), width=1)

    dent_cx = 260 if seed == 42 else 220
    for r in range(55, 4, -2):
        shade = int(60 + (55 - r) * 1.1)
        draw.ellipse([dent_cx - r, 275 - int(r * 0.65), dent_cx + r, 275 + int(r * 0.65)], fill=(shade, shade + 4, shade + 10))

    for dy in (-12, -5, 2, 9, 15):
        draw.line([(165, 285 + dy), (355, 270 + dy)], fill=(235, 235, 230), width=2)
        draw.line([(170, 287 + dy), (350, 272 + dy)], fill=(55, 55, 60), width=1)

    draw.rectangle([475, 225, 565, 272], fill=(165, 28, 28), outline=(40, 20, 20), width=3)
    draw.polygon([(495, 226), (545, 226), (528, 270), (485, 270)], fill=(30, 22, 24))
    draw.line([(480, 230), (558, 268)], fill=(250, 215, 205), width=2)
    draw.ellipse([480, 295, 610, 415], fill=(26, 26, 28), outline=(15, 15, 16), width=4)

    img = img.filter(ImageFilter.GaussianBlur(radius=0.6))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="JPEG", quality=88)
    return output_path


def has_real_cardd_sample_image(repo_root: Path, filename: str = "000023.jpg") -> bool:
    """Returns True when the local CarDD_300 sample image is available on disk."""
    return (Path(repo_root) / "datasets" / "CarDD_300" / "test" / "images" / filename).is_file()


def get_sample_vehicle_image_path(repo_root: Path, alternate: bool = False) -> Path:
    """Returns real CarDD_300 sample image if present locally, else deterministic synthetic fixture."""
    target_name = "000042.jpg" if alternate else "000023.jpg"
    cardd_candidate = Path(repo_root) / "datasets" / "CarDD_300" / "test" / "images" / target_name
    if cardd_candidate.is_file():
        return cardd_candidate

    fixture = SAMPLE_SYNTHETIC_IMAGE_ALT if alternate else SAMPLE_SYNTHETIC_IMAGE
    if not fixture.is_file():
        generate_synthetic_vehicle_damage_image(fixture, seed=43 if alternate else 42)
    return fixture
