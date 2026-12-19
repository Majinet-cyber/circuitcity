# Clothing: sports merchandise / jerseys (owner, 2026-12-18)

Expand the existing jersey experience (keep the premium dashboard and gamified jersey pick).

1. **Catalogue:** all 20 current Premier League clubs, 30 NBA, 32 NFL = 82 teams, checked against the
   official league directories. Seasonal updates never remove stock tied to relegated teams / old seasons.
2. **Art:** a distinct jersey per team in its colours — football shirt, basketball vest, American-football
   jersey silhouettes. Licensed official art only where properly licensed; otherwise original team-colour
   drawings with **no logos, crests or sponsor art and no claim of authenticity**. Local optimised SVGs with
   source/licence notes (assetlib, `jerseys.py`).
3. **Pick:** sport → league → team → jersey type → size → quantity and price; search, filter, favourites,
   multi-select teams; green app icons.
4. **Variations:** home, away, third, alternate, retro; adult and kids sizes; long/short sleeve; blank;
   player name + number; merchant-defined; optional season. Never label merchant stock "official/authentic".
5. **Bulk:** many teams in one save (e.g. Arsenal 20, Man United 15, Chelsea 10, Lakers 12, Bulls 8,
   Chiefs 5), split across sizes and variants, through the shared stock-receiving engine and scanner.
6. **Selling:** scan, team, size, name/number printing with optional customisation charge, preorders /
   deposits / balances where supported; deduct the exact variant.
7. **Analytics (real data only):** best-selling teams, popular sizes, most profitable jerseys, sales by
   league, availability, slow movers, customisation revenue.
8. **Acceptance:** 82 teams, each distinct; no missing/broken SVGs; bulk team + variant stocking; no IMEI
   rule on scans; existing clothing intact; premium on desktop + mobile; seeded catalogue never becomes
   merchant inventory. Release through the normal workflow (owner approves the push).

Builds on: `inventory/services/stock_receiving.py` (shared engine, clothing adapter),
`stock_in_variants` (parent + colour/size variants), `static/js/em-scan.js` (barcode mode, no IMEI rule).
