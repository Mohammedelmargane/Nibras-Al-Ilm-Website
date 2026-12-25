# Test fixtures

`cairo.ttf` is `frontend/public/fonts/cairo.woff2` decompressed to a plain sfnt with fontTools (same
outlines), because node-canvas cannot read WOFF2. Used by tests only and never shipped to a browser.
SIL OFL 1.1; the licence travels in the font's `name` table.

If the shipped `cairo.woff2` is replaced, regenerate this from `backend/`:

```bash
.venv/bin/python -c "
from fontTools.ttLib import TTFont
f = TTFont('../frontend/public/fonts/cairo.woff2'); f.flavor = None
f.save('../frontend/lib/canvas/__fixtures__/cairo.ttf')"
```
