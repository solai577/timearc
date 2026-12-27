"""Build a self-contained TimeArc wordmark SVG with the Poppins font embedded."""
from base64 import b64encode
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "web" / "assets" / "fonts" / "poppins-600.woff2"
OUT = ROOT / "brand" / "timearc-wordmark.svg"

font_data = b64encode(FONT.read_bytes()).decode("ascii")

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="760" height="220" viewBox="0 0 760 220">
  <defs>
    <style>
      @font-face {{
        font-family: "Poppins Embedded";
        src: url("data:font/woff2;base64,{font_data}") format("woff2");
        font-weight: 600;
        font-style: normal;
      }}
    </style>
    <linearGradient id="ring" x1="180" y1="150" x2="860" y2="880" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#8B5CF6"/>
      <stop offset="0.52" stop-color="#5B8DEF"/>
      <stop offset="1" stop-color="#2DD4BF"/>
    </linearGradient>
    <linearGradient id="dot" x1="730" y1="310" x2="850" y2="440" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFC24B"/>
      <stop offset="1" stop-color="#FF7A59"/>
    </linearGradient>
  </defs>
  <g transform="translate(24 32) scale(0.15)">
    <path d="M 807.4 564.1 A 300 300 0 1 1 704.8 282.2"
          fill="none" stroke="url(#ring)" stroke-width="108" stroke-linecap="round"/>
    <circle cx="784" cy="385" r="50" fill="url(#dot)"/>
  </g>
  <text x="194" y="138" fill="#17181F" font-family="Poppins Embedded, Poppins, sans-serif"
        font-size="92" font-weight="600" letter-spacing="-3">TimeArc</text>
  <text x="198" y="178" fill="#6B6F7D" font-family="Poppins Embedded, Poppins, sans-serif"
        font-size="12" font-weight="600" letter-spacing="4.2">LOCAL SCREEN TIME</text>
</svg>
'''

OUT.write_text(svg, encoding="utf-8")
print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")
