"""Build a multi-size Windows .ico from the PNG exports in web/assets."""
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "web" / "assets"
SIZES = [256, 128, 64, 48, 32, 24, 16]

pngs = []
for size in SIZES:
    path = ASSETS / f"icon-{size}.png"
    pngs.append((size, path.read_bytes()))

header = struct.pack("<HHH", 0, 1, len(pngs))
offset = 6 + 16 * len(pngs)
entries = b""
blobs = b""
for size, data in pngs:
    dim = 0 if size == 256 else size
    entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
    blobs += data

out = ROOT / "TimeArc.ico"
out.write_bytes(header + entries + blobs)
print(f"wrote {out} ({out.stat().st_size} bytes, {len(pngs)} sizes)")
