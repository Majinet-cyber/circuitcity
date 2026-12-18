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
    short: str = ""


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
    T("arsenal", "Arsenal", "premier_league", "#db0007", "#ffffff", "sleeves", "#ffffff", aliases=("arsenal fc", "gunners")),
    T("chelsea", "Chelsea", "premier_league", "#034694", "#034694", "plain", "#ffffff", aliases=("chelsea fc",)),
    T("liverpool", "Liverpool", "premier_league", "#c8102e", "#c8102e", "plain", "#ffffff", aliases=("liverpool fc",)),
    T("manchester-united", "Manchester United", "premier_league", "#da291c", "#da291c", "plain", "#ffffff", aliases=("man united", "man utd")),
    T("manchester-city", "Manchester City", "premier_league", "#6cabdd", "#6cabdd", "plain", "#ffffff", aliases=("man city",)),
    T("tottenham", "Tottenham Hotspur", "premier_league", "#ffffff", "#ffffff", "plain", "#132257", aliases=("spurs",)),
    T("newcastle", "Newcastle United", "premier_league", "#ffffff", "#241f20", "stripes", "#241f20"),
    T("real-madrid", "Real Madrid", "europe_club", "#ffffff", "#ffffff", "plain", "#febe10"),
    T("barcelona", "FC Barcelona", "europe_club", "#a50044", "#004d98", "stripes", "#edbb00", aliases=("barca",)),
    T("atletico-madrid", "Atlético Madrid", "europe_club", "#cb3524", "#ffffff", "stripes", "#272e61", aliases=("atletico",)),
    T("bayern-munich", "Bayern Munich", "europe_club", "#dc052d", "#dc052d", "plain", "#ffffff", aliases=("bayern",)),
    T("borussia-dortmund", "Borussia Dortmund", "europe_club", "#fde100", "#fde100", "plain", "#111827", aliases=("dortmund", "bvb")),
    T("psg", "Paris Saint-Germain", "europe_club", "#004170", "#da291c", "centre", "#ffffff", aliases=("paris saint germain",)),
    T("juventus", "Juventus", "europe_club", "#ffffff", "#111827", "stripes", "#111827", aliases=("juve",)),
    T("ac-milan", "AC Milan", "europe_club", "#fb090b", "#111827", "stripes", "#111827", aliases=("milan",)),
    T("inter-milan", "Inter Milan", "europe_club", "#0068a8", "#111827", "stripes", "#111827", aliases=("inter",)),

    # 2026/27 Premier League, NBA and NFL. Names from official league directories.
    # Colours are illustrative traditional palettes, not official season-specific kits.
    T("afc-bournemouth", "AFC Bournemouth", "premier_league", "#da291c", "#000000", "stripes", "#000000", short="BAF"),
    T("aston-villa", "Aston Villa", "premier_league", "#670e36", "#95bfe5", "sleeves", "#95bfe5", short="AVL"),
    T("brentford", "Brentford", "premier_league", "#e30613", "#ffffff", "stripes", "#ffffff", short="BRE"),
    T("brighton", "Brighton & Hove Albion", "premier_league", "#0057b8", "#ffffff", "stripes", "#ffffff", short="BHA"),
    T("coventry-city", "Coventry City", "premier_league", "#6caddf", "#ffffff", "plain", "#ffffff", short="COV"),
    T("crystal-palace", "Crystal Palace", "premier_league", "#1b458f", "#c4122e", "stripes", "#c4122e", short="CRY"),
    T("everton", "Everton", "premier_league", "#003399", "#ffffff", "plain", "#ffffff", short="EVE"),
    T("fulham", "Fulham", "premier_league", "#ffffff", "#000000", "plain", "#000000", short="FUL"),
    T("hull-city", "Hull City", "premier_league", "#f18a01", "#000000", "stripes", "#000000", short="HUL"),
    T("ipswich-town", "Ipswich Town", "premier_league", "#0044a9", "#ffffff", "plain", "#ffffff", short="IPS"),
    T("leeds-united", "Leeds United", "premier_league", "#ffffff", "#ffcd00", "plain", "#ffcd00", short="LEE"),
    T("nottingham-forest", "Nottingham Forest", "premier_league", "#dd0000", "#ffffff", "plain", "#ffffff", short="NFO"),
    T("sunderland", "Sunderland", "premier_league", "#eb172b", "#ffffff", "stripes", "#ffffff", short="SUN"),
    T("atlanta-hawks", "Atlanta Hawks", "nba", "#e03a3e", "#c1d32f", "plain", "#c1d32f", short="ATL"),
    T("boston-celtics", "Boston Celtics", "nba", "#007a33", "#ffffff", "plain", "#ffffff", short="BOS"),
    T("brooklyn-nets", "Brooklyn Nets", "nba", "#000000", "#ffffff", "plain", "#ffffff", short="BKN"),
    T("charlotte-hornets", "Charlotte Hornets", "nba", "#1d1160", "#00788c", "plain", "#00788c", short="CHA"),
    T("chicago-bulls", "Chicago Bulls", "nba", "#ce1141", "#000000", "plain", "#000000", short="CHI"),
    T("cleveland-cavaliers", "Cleveland Cavaliers", "nba", "#860038", "#fdbb30", "plain", "#fdbb30", short="CLE"),
    T("dallas-mavericks", "Dallas Mavericks", "nba", "#00538c", "#b8c4ca", "plain", "#b8c4ca", short="DAL"),
    T("denver-nuggets", "Denver Nuggets", "nba", "#0e2240", "#fec524", "plain", "#fec524", short="DEN"),
    T("detroit-pistons", "Detroit Pistons", "nba", "#c8102e", "#1d42ba", "plain", "#1d42ba", short="DET"),
    T("golden-state-warriors", "Golden State Warriors", "nba", "#1d428a", "#ffc72c", "plain", "#ffc72c", short="GSW"),
    T("houston-rockets", "Houston Rockets", "nba", "#ce1141", "#000000", "plain", "#000000", short="HOU"),
    T("indiana-pacers", "Indiana Pacers", "nba", "#002d62", "#fdbb30", "plain", "#fdbb30", short="IND"),
    T("la-clippers", "LA Clippers", "nba", "#c8102e", "#1d428a", "plain", "#1d428a", short="LAC"),
    T("los-angeles-lakers", "Los Angeles Lakers", "nba", "#552583", "#fdb927", "plain", "#fdb927", short="LAL"),
    T("memphis-grizzlies", "Memphis Grizzlies", "nba", "#5d76a9", "#12173f", "plain", "#12173f", short="MEM"),
    T("miami-heat", "Miami Heat", "nba", "#98002e", "#f9a01b", "plain", "#f9a01b", short="MIA"),
    T("milwaukee-bucks", "Milwaukee Bucks", "nba", "#00471b", "#eee1c6", "plain", "#eee1c6", short="MIL"),
    T("minnesota-timberwolves", "Minnesota Timberwolves", "nba", "#0c2340", "#78be20", "plain", "#78be20", short="MIN"),
    T("new-orleans-pelicans", "New Orleans Pelicans", "nba", "#0c2340", "#c8102e", "plain", "#c8102e", short="NOP"),
    T("new-york-knicks", "New York Knicks", "nba", "#006bb6", "#f58426", "plain", "#f58426", short="NYK"),
    T("oklahoma-city-thunder", "Oklahoma City Thunder", "nba", "#007ac1", "#ef3b24", "plain", "#ef3b24", short="OKC"),
    T("orlando-magic", "Orlando Magic", "nba", "#0077c0", "#c4ced4", "plain", "#c4ced4", short="ORL"),
    T("philadelphia-76ers", "Philadelphia 76ers", "nba", "#006bb6", "#ed174c", "plain", "#ed174c", short="PHI"),
    T("phoenix-suns", "Phoenix Suns", "nba", "#1d1160", "#e56020", "plain", "#e56020", short="PHX"),
    T("portland-trail-blazers", "Portland Trail Blazers", "nba", "#e03a3e", "#000000", "plain", "#000000", short="POR"),
    T("sacramento-kings", "Sacramento Kings", "nba", "#5a2d81", "#63727a", "plain", "#63727a", short="SAC"),
    T("san-antonio-spurs", "San Antonio Spurs", "nba", "#000000", "#c4ced4", "plain", "#c4ced4", short="SAS"),
    T("toronto-raptors", "Toronto Raptors", "nba", "#ce1141", "#000000", "plain", "#000000", short="TOR"),
    T("utah-jazz", "Utah Jazz", "nba", "#3e1a65", "#6cace4", "plain", "#6cace4", short="UTA"),
    T("washington-wizards", "Washington Wizards", "nba", "#002b5c", "#e31837", "plain", "#e31837", short="WAS"),
    T("arizona-cardinals", "Arizona Cardinals", "nfl", "#97233f", "#000000", "plain", "#000000", short="ARI"),
    T("atlanta-falcons", "Atlanta Falcons", "nfl", "#a71930", "#000000", "plain", "#000000", short="ATL"),
    T("baltimore-ravens", "Baltimore Ravens", "nfl", "#241773", "#000000", "plain", "#000000", short="BAL"),
    T("buffalo-bills", "Buffalo Bills", "nfl", "#00338d", "#c60c30", "plain", "#c60c30", short="BUF"),
    T("carolina-panthers", "Carolina Panthers", "nfl", "#0085ca", "#101820", "plain", "#101820", short="CAR"),
    T("chicago-bears", "Chicago Bears", "nfl", "#0b162a", "#c83803", "plain", "#c83803", short="CHI"),
    T("cincinnati-bengals", "Cincinnati Bengals", "nfl", "#fb4f14", "#000000", "plain", "#000000", short="CIN"),
    T("cleveland-browns", "Cleveland Browns", "nfl", "#311d00", "#ff3c00", "plain", "#ff3c00", short="CLE"),
    T("dallas-cowboys", "Dallas Cowboys", "nfl", "#003594", "#869397", "plain", "#869397", short="DAL"),
    T("denver-broncos", "Denver Broncos", "nfl", "#fb4f14", "#002244", "plain", "#002244", short="DEN"),
    T("detroit-lions", "Detroit Lions", "nfl", "#0076b6", "#b0b7bc", "plain", "#b0b7bc", short="DET"),
    T("green-bay-packers", "Green Bay Packers", "nfl", "#203731", "#ffb612", "plain", "#ffb612", short="GB"),
    T("houston-texans", "Houston Texans", "nfl", "#03202f", "#a71930", "plain", "#a71930", short="HOU"),
    T("indianapolis-colts", "Indianapolis Colts", "nfl", "#002c5f", "#ffffff", "plain", "#ffffff", short="IND"),
    T("jacksonville-jaguars", "Jacksonville Jaguars", "nfl", "#006778", "#d7a22a", "plain", "#d7a22a", short="JAX"),
    T("kansas-city-chiefs", "Kansas City Chiefs", "nfl", "#e31837", "#ffb81c", "plain", "#ffb81c", short="KC"),
    T("las-vegas-raiders", "Las Vegas Raiders", "nfl", "#000000", "#a5acaf", "plain", "#a5acaf", short="LV"),
    T("los-angeles-chargers", "Los Angeles Chargers", "nfl", "#0080c6", "#ffc20e", "plain", "#ffc20e", short="LAC"),
    T("los-angeles-rams", "Los Angeles Rams", "nfl", "#003594", "#ffa300", "plain", "#ffa300", short="LAR"),
    T("miami-dolphins", "Miami Dolphins", "nfl", "#008e97", "#fc4c02", "plain", "#fc4c02", short="MIA"),
    T("minnesota-vikings", "Minnesota Vikings", "nfl", "#4f2683", "#ffc62f", "plain", "#ffc62f", short="MIN"),
    T("new-england-patriots", "New England Patriots", "nfl", "#002244", "#c60c30", "plain", "#c60c30", short="NE"),
    T("new-orleans-saints", "New Orleans Saints", "nfl", "#101820", "#d3bc8d", "plain", "#d3bc8d", short="NO"),
    T("new-york-giants", "New York Giants", "nfl", "#0b2265", "#a71930", "plain", "#a71930", short="NYG"),
    T("new-york-jets", "New York Jets", "nfl", "#125740", "#ffffff", "plain", "#ffffff", short="NYJ"),
    T("philadelphia-eagles", "Philadelphia Eagles", "nfl", "#004c54", "#a5acaf", "plain", "#a5acaf", short="PHI"),
    T("pittsburgh-steelers", "Pittsburgh Steelers", "nfl", "#101820", "#ffb612", "plain", "#ffb612", short="PIT"),
    T("san-francisco-49ers", "San Francisco 49ers", "nfl", "#aa0000", "#b3995d", "plain", "#b3995d", short="SF"),
    T("seattle-seahawks", "Seattle Seahawks", "nfl", "#002244", "#69be28", "plain", "#69be28", short="SEA"),
    T("tampa-bay-buccaneers", "Tampa Bay Buccaneers", "nfl", "#d50a0a", "#34302b", "plain", "#34302b", short="TB"),
    T("tennessee-titans", "Tennessee Titans", "nfl", "#0c2340", "#4b92db", "plain", "#4b92db", short="TEN"),
    T("washington-commanders", "Washington Commanders", "nfl", "#5a1414", "#ffb612", "plain", "#ffb612", short="WAS"),
]
TEAMS_BY_SLUG = {t.slug: t for t in TEAMS}
GROUP_LABELS = {"malawi": "Malawi clubs", "national": "National teams", "africa_club": "African clubs",
                "europe_club": "European clubs", "premier_league": "Premier League", "nba": "NBA", "nfl": "NFL"}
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


def _sports_jersey_svg(team: Team) -> str:
    """Original identifiable silhouette + plain team initials; no crest or sponsor."""
    p, s = _clean(team.primary, NEUTRAL[0]), _clean(team.secondary, NEUTRAL[1])
    if team.group == "premier_league":
        base = jersey_svg(p, s, team.pattern, team.trim, title=f"{team.name} jersey illustration")
        mark = (f'<rect x="20" y="27" width="24" height="12" rx="3" fill="#ffffff" fill-opacity=".92"/>'
                f'<text x="32" y="35.5" font-family="sans-serif" font-size="7" font-weight="700" text-anchor="middle" fill="#172033">{escape(team.short)}</text>')
        return base.replace("</svg>", mark + "</svg>")
    body = ("M17 6h9c0 7 12 7 12 0h9l3 13-5 11v27H19V30l-5-11z" if team.group == "nba"
            else "M21 6h22l15 8 3 12-11 5-4-7v34H18V24l-4 7-11-5 3-12z")
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img">'
            f'<title>{escape(team.name)} jersey illustration</title>'
            f'<defs><clipPath id="kit"><path d="{body}"/></clipPath></defs>'
            f'<path d="{body}" fill="{p}" stroke="#344054" stroke-opacity=".4" stroke-width="1"/>'
            f'<g clip-path="url(#kit)" fill="{s}"><rect x="13" y="0" width="5" height="64"/><rect x="46" y="0" width="5" height="64"/>'
            f'<path d="M23 5h18l-3 6H26z"/><rect x="3" y="19" width="58" height="3"/></g>'
            '<rect x="20" y="28" width="24" height="12" rx="3" fill="#ffffff" fill-opacity=".94"/>'
            f'<text x="32" y="36.5" font-family="sans-serif" font-size="7" font-weight="700" text-anchor="middle" fill="#172033">{escape(team.short)}</text>'
            '</svg>\n')


def team_jersey_svg(team: Team) -> str:
    if team.short:
        return _sports_jersey_svg(team)
    if not team.colours_verified:
        return jersey_svg(*NEUTRAL[:2], "plain", NEUTRAL[2], title=f"{team.name} jersey (choose kit colours)")
    return jersey_svg(team.primary, team.secondary, team.pattern, team.trim, title=f"{team.name} home jersey")
