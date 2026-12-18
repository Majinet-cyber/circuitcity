# Clothing stock-in as short steps (owner request 2026-12-18)

Today clothing stock-in feels like a long form. Make it a few quick steps, not a form:

1. **Pick the item** (picture tiles from the asset registry, e.g. Jeans, T-shirt, Dress, Shoes).
2. **Pick the type** for that item (e.g. jeans: skinny, straight, slim, bootcut, cargo, mom, ripped), with real
   SVG pictures, then **sizes and quantity** on the same screen (size chips with +/- counters).
3. **Price** (cost and selling price, unknown cost stays unknown, never zero) and **Done** (shared success screen).

Rules: real registry SVGs (add new art to `assetlib/svg_sources.py`, no letter-in-a-circle placeholders); reuse the
shared picker/stock-in (`catalog/pick.py`, `product_pick.js`), not a clothing-only copy; existing clothing
products, sizes and stock untouched; 3–4 screens maximum; works at 320 px; tests + rendered check before shipping.
