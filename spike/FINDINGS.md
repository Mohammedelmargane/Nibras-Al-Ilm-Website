# Spike: can Fabric.js v6 render Arabic on canvas?

**Verdict up front.** Plain `fabric.Textbox` with `direction: 'rtl'` is sufficient for
flat text — joining, ligatures, RTL order and bidi all come out pixel-identical to the
browser's own text stack. It is **not** sufficient for text on a curved path, which is
exactly what the stole designs need. Curved Arabic needs pre-shaping (harfbuzzjs) with
glyphs rendered as paths; there is no configuration of Fabric's `path` option that fixes it.

Run `spike/arabic-canvas.html` in a browser to see all of it. The file is self-contained
— Fabric 6.9.1 and the Cairo subset are both embedded as base64 — so it opens straight
off the filesystem with no server and no network, and the type is deterministic. It
prints `navigator.userAgent` at the top, and the results table there re-measures every
metric in whatever browser opened it and flags any deviation from the Chromium baseline
recorded below. That is the cross-browser check; screenshot it per browser.

Tested with Fabric **6.9.1**, Chromium **151.0.7922.34** (headless, Linux), Cairo v31.

---

## The rule that decides everything

Fabric hands a whole line to a single `fillText` — letting the browser's shaper do the
work — only under this condition (`Text.prototype._renderChars`, fabric 6.9.1):

```js
shortCut = !isJustify && this.charSpacing === 0 && this.isEmptyStyles(lineIndex) && !path
```

When the shortcut holds, Arabic is correct because **the browser** shapes it, not Fabric.
When it does not hold, Fabric walks the line and emits a separate `fillText` per style run
— and with a `path`, one `fillText` per grapheme. Each `fillText` is shaped in isolation,
so letters fall back to isolated forms and joining dies at every seam.

Every result below is a consequence of that one line.

## What was asked for

| Test | Result |
|---|---|
| Letter joining (initial/medial/final) | **Correct.** `نبراس` shapes to 103px vs 141px for the isolated glyphs summed — a 27% collapse, matching native exactly. |
| lam-alef ligature `لا` | **Correct.** 28px vs 41px for `ل` + `ا` separately; renders as the single ligature glyph. |
| RTL word ordering | **Correct.** Identical to the DOM and to native `fillText`. |
| Mixed Arabic + Latin | **Correct.** `خريج 2026 Computer Engineering` renders identically to native `fillText`; bidi reordering is the browser's, and Fabric does not disturb it. |
| Text on a curved path | **Broken.** Isolated letterforms, reversed word order, and the text is not placed on its own path. |

Correctness was measured two ways, not by eye alone: ink bounding-box width, and a
count of connected ink blobs (joined letters merge into one blob, isolated ones do
not — a metric that is immune to sub-pixel alignment noise). For all four target
strings Fabric and native `fillText` agree on **both**:

| String | ink width (fabric / native) | blobs (fabric / native) |
|---|---|---|
| `نبراس العلم` | 204 / 204 | 7 / 7 |
| `خريج كلية الهندسة المعلوماتية` | 551 / 551 | 27 / 27 |
| `لا إله إلا الله` | 201 / 201 | 11 / 11 |
| `خريج 2026 Computer Engineering` | 611 / 610 | 31 / 31 |

`دفعة ٢٠٢٦` renders correctly with Arabic-Indic digits.

## What else broke

These were not on the list but all three are things a stole configurator would plausibly do.

**Per-character styling destroys shaping.** Colouring two letters of a word splits the
line into three style runs, each shaped alone. Blob count drops 7 → 5 as isolated forms
collide and overlap. **Users cannot be allowed to colour individual letters** of an Arabic
run — only whole text objects.

**`charSpacing` destroys shaping.** Any non-zero value forces glyph-by-glyph rendering:
ink grows 204px → 223px and the word visibly falls apart. **No letter-spacing control on
Arabic text.**

**`textAlign: 'justify'` is survivable but changes metrics.** It renders word-by-word, so
joining survives inside each word (blobs stay at 7), but spacing is redistributed from
Fabric's own approximate measurements.

**Multi-glyph ligatures are mis-measured.** Fabric derives per-grapheme widths from
pairwise `measureText` deltas, which captures two-glyph cases but not longer ones. `الله`
measures 63.03px against a true shaped width of 58px — **8.7% too wide**. Rendering is
still correct; the *bounding box* is wrong, which propagates into centring, auto-fit and
wrap decisions. Everything else tested was within 2%.

**Caret and selection are approximate.** RTL selection does map to the correct letters
(Fabric mirrors correctly — my first overlay attempt suggested otherwise and was wrong;
Fabric's own selection rendering is right). But 4 of 11 `__charBounds` boxes overlap their
neighbour, because a per-character box is not well defined once letters join. Selection
edges land mid-glyph. Usable for a configurator, not for a text editor.

**Textbox wrapping works.** Breaks on word boundaries, right-aligned, shaping intact.

## Path text, in detail

Two independent bugs, which the spike separates side by side:

1. **Placement.** As constructed, the text renders nowhere near its own path — the object
   reports `left: 0, top: 0` while the path sits elsewhere. Fixable by setting
   `originX/originY: 'center'` and `left`/`top` to the path's bounding-box centre.
2. **Shaping.** Fixing placement changes nothing about the letters. Every variant tried —
   `direction` rtl and ltr, `pathSide` left and right, and manually pre-reversing the
   string — produces isolated, unjoined letterforms. `pathSide: 'right'` additionally
   renders them mirrored.

This is structural, not a misconfiguration: with a `path` set, `timeToRender` is true on
every iteration, so each grapheme is its own `fillText` with its own translate/rotate.
Nothing short of feeding Fabric already-shaped glyphs will change it.

## Recommendation

**Flat text: ship plain `fabric.Textbox` with `direction: 'rtl'`.** No harfbuzz needed.
Enforce as hard constraints: no per-character styles, `charSpacing` always 0, and treat
Fabric's reported width as approximate (up to ~9% wide on ligature-heavy strings) rather
than as a layout source of truth.

**Curved text: needs harfbuzzjs pre-shaping, glyphs emitted as `fabric.Path` objects.**
Shape the string with harfbuzz, get the glyph IDs and positions, pull outlines from the
font, then distribute those outlines along the arc yourself. Fabric becomes a renderer of
paths, not of text — which also means curved text stops being editable-in-place and
becomes a re-generate-on-change object.

Worth evaluating before committing to that: SVG `<textPath>` shapes Arabic correctly on a
curve using the browser's own shaper, at zero implementation cost. It would mean the
curved element is not a native Fabric text object, so it is a real architectural
trade-off against pre-shaping — but it is a much smaller lift and should be measured
first.

Two things to settle before this decision is locked:

- **Cross-browser.** Everything here is one Chromium build on Linux. Shaping is the
  *browser's*, so Safari and Firefox may differ. Open the same file in each before
  relying on the flat-text verdict.
- **Server parity (SPEC §6, hard rule 1).** The print artefact is rendered server-side, so
  the server's shaper must agree with the browser's or the preview will lie. If curved text
  goes the harfbuzz route, the server must run the same shaping to produce the same glyph
  positions — which is an argument *for* harfbuzz over `<textPath>`, since it makes client
  and server share one deterministic shaping step. This spike did not test the server side
  at all.
