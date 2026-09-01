// The §5.1 vinyl colour cap, as a pure rule (SPEC §5.1, Rule 4).
//
// §5.1: *"Enforce a configurable maximum distinct vinyl colours per design (default 4). **Block**
// adding a fifth with an explanatory message."* Block, not warn — until now the editor rendered the
// message and let the fifth colour through anyway, and the only thing that actually refused was the
// server (`design.too_many_colors`), asynchronously, on the next debounced quote.
//
// The count this measures is the one `deriveUsedColors` produces and the one
// `services/design_validation._check_vinyl_colors` enforces: distinct lowercase fills **and painted
// strokes**, over the whole design rather than per panel. The two must agree, or the palette blocks
// at a different point from the server and the customer is told the wrong thing.
//
// **`max` comes from the `configurator.max_vinyl_colors` Setting** by way of the config query — it
// is never a constant here (Rule 4). A non-positive `max` means the config has not loaded yet, and
// an unloaded cap must not block a gesture: the server is the authority either way, and refusing
// colours because a query is in flight would be a worse failure than allowing one the server will
// reject with its own specific message.

// Whether painting with `hex` would push the design past the cap.
//
// A colour **already in the design is never blocked** — repainting an object in a colour the design
// carries changes no count, and blocking it would strand a customer at the cap with no way to
// rearrange what they have.
export function isColorBlockedByCap(used: string[], hex: string, max: number): boolean {
  if (max <= 0) return false;
  const wanted = hex.toLowerCase();
  if (used.some((color) => color.toLowerCase() === wanted)) return false;
  return used.length >= max;
}
