"""Football jerseys: one original shirt drawing, coloured per team or by the merchant.

No club crests, sponsor logos or kit artwork are reproduced: the drawing is a
plain shirt in the team's traditional home colours, which is how sellers
describe them ("Arsenal home, red with white sleeves").

`colours_verified=False` means we have not confirmed the colours; those teams
render in neutral grey until the merchant picks the kit colours themselves.
Seasons are not seeded: kit designs change yearly and we only record what we
can verify.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

PATTERNS = ("plain", "stripes", "hoops", "halves", "sash", "sleeves", "centre")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
NEUTRAL = ("#cbd5e1", "#94a3b8", "#64748b")

BODY = "M22 6 14 9 4 18l6 10 6-4v34h32V24l6 4 6-10-10-9-8-3c-2 5-6 8-10 8s-8-3-10-8z"
LEFT_SLEEVE = "M14 9 4 18l6 10 6-4z"
RIGHT_SLEEVE = "M50 9l10 9-6 10-6-4z"


@dataclass(frozen=True)
class Team:
    slug: str
    name: str
    group: str  # "malawi", "africa_club", "europe_club", "national"
    primary: str = NEUTRAL[0]
    secondary: str = NEUTRAL[1]
    pattern: str = "plain"
    trim: str = NEUTRAL[2]
    colours_verified: bool = True
    aliases: tuple = ()


T = Team
TEAMS: list[Team] = [
    # Malawi Super League: names only until colours are confirmed with merchants.
    T("nyasa-big-bullets", "Nyasa Big Bullets", "malawi", colours_verified=False, aliases=("bullets", "big bullets")),
    T("mighty-wanderers", "Mighty Wanderers", "malawi", colours_verified=False, aliases=("wanderers", "nomads", "mighty mukuru wanderers")),
    T("silver-strikers", "Silver Strikers", "malawi", colours_verified=False, aliases=("silver",)),
    T("civil-service-united", "Civil Service United", "malawi", colours_verified=False, aliases=("civo",)),
    T("moyale-barracks", "Moyale Barracks", "malawi", colours_verified=False),
    T("blue-eagles", "Blue Eagles", "malawi", colours_verified=False),
    T("kamuzu-barracks", "Kamuzu Barracks", "malawi", colours_verified=False, aliases=("kb",)),
    T("mafco", "MAFCO", "malawi", colours_verified=False),
    T("mighty-tigers", "Mighty Tigers", "malawi", colours_verified=False),
    T("karonga-united", "Karonga United", "malawi", colours_verified=False),
    T("dedza-dynamos", "Dedza Dynamos", "malawi", colours_verified=False),
    T("ekwendeni-hammers", "Ekwendeni Hammers", "malawi", colours_verified=False),
    # National teams (traditional home colours)
    T("malawi", "Malawi (Flames)", "national", "#ce1126", "#ce1126", "plain", "#111827", aliases=("flames", "malawi national team")),
    T("zambia", "Zambia", "national", "#198a00", "#198a00", "plain", "#ef7d00", aliases=("chipolopolo",)),
    T("zimbabwe", "Zimbabwe", "national", "#ffd200", "#ffd200", "plain", "#319208", aliases=("warriors",)),
    T("south-africa", "South Africa", "national", "#ffb612", "#ffb612", "plain", "#007a4d", aliases=("bafana bafana",)),
    T("nigeria", "Nigeria", "national", "#008751", "#008751", "plain", "#ffffff", aliases=("super eagles",)),
    T("ghana", "Ghana", "national", "#ffffff", "#ffffff", "plain", "#111827", aliases=("black stars",)),
    T("senegal", "Senegal", "national", "#ffffff", "#ffffff", "plain", "#00853f"),
    T("morocco", "Morocco", "national", "#c1272d", "#c1272d", "plain", "#006233"),
    T("egypt", "Egypt", "national", "#ce1126", "#ce1126", "plain", "#ffffff"),
    T("cameroon", "Cameroon", "national", "#007a5e", "#007a5e", "plain", "#ce1126"),
    T("brazil", "Brazil", "national", "#ffdc02", "#ffdc02", "plain", "#009c3b"),
    T("argentina", "Argentina", "national", "#75aadb", "#ffffff", "stripes", "#111827"),
    T("france", "France", "national", "#002654", "#002654", "plain", "#ffffff"),
    T("germany", "Germany", "national", "#ffffff", "#ffffff", "plain", "#111827"),
    T("england", "England", "national", "#ffffff", "#ffffff", "plain", "#1d2856"),
    T("portugal", "Portugal", "national", "#c8102e", "#c8102e", "plain", "#046a38"),
    T("spain", "Spain", "national", "#c60b1e", "#c60b1e", "plain", "#ffc400"),
    T("netherlands", "Netherlands", "national", "#f36c21", "#f36c21", "plain", "#111827"),
    T("italy", "Italy", "national", "#0066b3", "#0066b3", "plain", "#ffffff"),
    # African clubs
    T("kaizer-chiefs", "Kaizer Chiefs", "africa_club", "#ffc72c", "#ffc72c", "plain", "#111827"),
    T("orlando-pirates", "Orlando Pirates", "africa_club", "#111827", "#111827", "plain", "#ffffff"),
    T("mamelodi-sundowns", "Mamelodi Sundowns", "africa_club", "#ffd200", "#ffd200", "plain", "#00843d"),
    T("al-ahly", "Al Ahly", "africa_club", "#e2001a", "#e2001a", "plain", "#ffffff"),
    # European clubs
    T("arsenal", "Arsenal", "europe_club", "#db0007", "#ffffff", "sleeves", "#ffffff", aliases=("arsenal fc", "gunners")),
    T("chelsea", "Chelsea", "europe_club", "#034694", "#034694", "plain", "#ffffff", aliases=("chelsea fc",)),
    T("liverpool", "Liverpool", "europe_club", "#c8102e", "#c8102e", "plain", "#ffffff", aliases=("liverpool fc",)),
    T("manchester-united", "Manchester United", "europe_club", "#da291c", "#da291c", "plain", "#ffffff", aliases=("man united", "man utd")),
    T("manchester-city", "Manchester City", "europe_club", "#6cabdd", "#6cabdd", "plain", "#ffffff", aliases=("man city",)),
    T("tottenham", "Tottenham Hotspur", "europe_club", "#ffffff", "#ffffff", "plain", "#132257", aliases=("spurs",)),
    T("newcastle", "Newcastle United", "europe_club", "#ffffff", "#241f20", "stripes", "#241f20"),
    T("real-madrid", "Real Madrid", "europe_club", "#ffffff", "#ffffff", "plain", "#febe10"),
    T("barcelona", "FC Barcelona", "europe_club", "#a50044", "#004d98", "stripes", "#edbb00", aliases=("barca",)),
    T("atletico-madrid", "Atlético Madrid", "europe_club", "#cb3524", "#ffffff", "stripes", "#272e61", aliases=("atletico",)),
    T("bayern-munich", "Bayern Munich", "europe_club", "#dc052d", "#dc052d", "plain", "#ffffff", aliases=("bayern",)),
    T("borussia-dortmund", "Borussia Dortmund", "europe_club", "#fde100", "#fde100", "plain", "#111827", aliases=("dortmund", "bvb")),
    T("psg", "Paris Saint-Germain", "europe_club", "#004170", "#da291c", "centre", "#ffffff", aliases=("paris saint germain",)),
    T("juventus", "Juventus", "europe_club", "#ffffff", "#111827", "stripes", "#111827", aliases=("juve",)),
    T("ac-milan", "AC Milan", "europe_club", "#fb090b", "#111827", "stripes", "#111827", aliases=("milan",)),
    T("inter-milan", "Inter Milan", "europe_club", "#0068a8", "#111827", "stripes", "#111827", aliases=("inter",)),
]
TEAMS_BY_SLUG = {t.slug: t for t in TEAMS}
GROUP_LABELS = {"malawi": "Malawi clubs", "national": "National teams", "africa_club": "African clubs",
                "europe_club": "European clubs"}
KIT_TYPES = ("Home", "Away", "Third", "Goalkeeper", "Training")
SIZES = ("Kids 4-6", "Kids 8-10", "Kids 12-14", "S", "M", "L", "XL", "XXL")


def _clean(colour: str, fallback: str) -> str:
    return colour if isinstance(colour, str) and HEX.match(colour) else fallback


def jersey_svg(primary: str, secondary: str | None = None, pattern: str = "plain", trim: str | None = None,
               title: str = "Jersey") -> str:
    """Return a standalone SVG. Colours must be #rrggbb; anything else falls back to neutral."""
    p = _clean(primary, NEUTRAL[0])
    s = _clean(secondary or p, p)
    t = _clean(trim or "#ffffff", "#ffffff")
    pattern = pattern if pattern in PATTERNS else "plain"
    layers = ""
    if pattern == "stripes":
        layers = "".join(f'<rect x="{x}" y="0" width="5" height="64" fill="{s}"/>' for x in (17, 27, 37, 47))
    elif pattern == "hoops":
        layers = "".join(f'<rect x="0" y="{y}" width="64" height="6" fill="{s}"/>' for y in (18, 30, 42, 54))
    elif pattern == "halves":
        layers = f'<rect x="32" y="0" width="32" height="64" fill="{s}"/>'
    elif pattern == "sash":
        layers = f'<path d="M12 10 22 6 56 58H44z" fill="{s}"/>'
    elif pattern == "centre":
        layers = f'<rect x="26" y="0" width="12" height="64" fill="{s}"/>'
    sleeves = (f'<path d="{LEFT_SLEEVE}" fill="{s}"/><path d="{RIGHT_SLEEVE}" fill="{s}"/>'
               if pattern == "sleeves" else "")
    uid = hashlib.md5(f"{p}{s}{pattern}{t}".encode()).hexdigest()[:8]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img">'
            f"<title>{escape(title)}</title>"
            f'<defs><clipPath id="j{uid}"><path d="{BODY}"/></clipPath></defs>'
            f'<g clip-path="url(#j{uid})"><rect width="64" height="64" fill="{p}"/>{layers}{sleeves}</g>'
            f'<path d="{BODY}" fill="none" stroke="#334155" stroke-opacity=".35" stroke-width="1.2"/>'
            f'<path d="M22 6c2 5 6 8 10 8s8-3 10-8" fill="none" stroke="{t}" stroke-width="2.5"/>'
            f'<path d="M5 19l6 9M59 19l-6 9" stroke="{t}" stroke-width="2"/>'
            "</svg>\n")


def team_jersey_svg(team: Team) -> str:
    if not team.colours_verified:
        return jersey_svg(*NEUTRAL[:2], "plain", NEUTRAL[2], title=f"{team.name} jersey (choose kit colours)")
    return jersey_svg(team.primary, team.secondary, team.pattern, team.trim, title=f"{team.name} home jersey")
