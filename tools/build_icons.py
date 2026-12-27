"""Build TimeArc icon exports from the canonical Free Ring artwork.

Run after replacing brand/free-ring.png or brand/free-ring-small.png.
"""
from pathlib import Path
from shutil import copyfile
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "brand"
ASSETS = ROOT / "web" / "assets"

MAIN_SIZES = [512, 256, 192, 128, 64, 48, 32]
SMALL_SIZES = [24, 16]


def load(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGBA")
    if image.size != (1024, 1024):
        raise SystemExit(f"{path} must be 1024x1024, got {image.size}")
    return image


def resize(image: Image.Image, size: int) -> Image.Image:
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    main_mark = load(BRAND / "free-ring.png")
    small_mark = load(BRAND / "free-ring-small.png")

    for size in MAIN_SIZES:
        resize(main_mark, size).save(ASSETS / f"icon-{size}.png", optimize=True)
    for size in SMALL_SIZES:
        resize(small_mark, size).save(ASSETS / f"icon-{size}.png", optimize=True)

    copyfile(BRAND / "free-ring.svg", ASSETS / "favicon.svg")
    copyfile(BRAND / "free-ring-mark.svg", ASSETS / "brand-mark.svg")

    preview_sizes = [16, 24, 32, 48, 64, 128]
    width, height = 760, 250
    preview = Image.new("RGBA", (width, height), (247, 246, 251, 255))
    x = 48
    for size in preview_sizes:
        source = small_mark if size in SMALL_SIZES else main_mark
        icon = resize(source, size)
        preview.alpha_composite(icon, (x, 110 - size // 2))
        x += max(size, 64) + 32
    preview.save(BRAND / "icon-preview.png", optimize=True)

    print("wrote:", ", ".join(f"icon-{s}.png" for s in sorted(MAIN_SIZES + SMALL_SIZES, reverse=True)))
    print("wrote: favicon.svg")
    print("wrote: brand/icon-preview.png")


if __name__ == "__main__":
    main()
