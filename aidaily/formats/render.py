"""Render a built format to JPEGs and run the visual gate on every slide."""
from pathlib import Path

from .. import desk
from .. import render as R


def render(built, outdir, gate=True):
    """Slides as 1080x1350 JPEGs in outdir. Returns (files, problems); problems are the gate's, per slide."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    files, held = [], []
    for name, html in built["slides"]:
        png = out / f"{name}.png"
        R.shoot(html, png, 1080, 1350)
        if gate:
            held += [f"visual gate, {name} slide: {x}" for x in desk._gate(html, png, None, "", "")]
        R.jpeg(png)
        png.unlink(missing_ok=True)
        files.append(f"{name}.jpg")
    return files, held
