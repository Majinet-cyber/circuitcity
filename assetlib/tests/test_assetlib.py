import pytest
from django.test import override_settings
from django.urls import reverse

from assetlib import jerseys, registry
from assetlib.sanitize import UnsafeUpload, clean_raster, clean_svg


def test_every_registry_file_exists():
    from django.contrib.staticfiles import finders

    missing = [a.path for a in registry.ASSETS if not finders.find(a.path)]
    assert missing == []


def test_ids_unique_and_canonical_payment_logos():
    assert len(registry.BY_ID) == len(registry.ASSETS)
    for key in ("Airtel Money", "airtel_money", "AIRTEL"):
        assert registry.resolve(key).id == "airtel-money"
    for key in ("Mpamba", "TNM Mpamba", "tnm"):
        assert registry.resolve(key).id == "tnm-mpamba"
    assert registry.resolve("PayChangu").id == "paychangu"
    assert registry.resolve("nothing-like-this") is None
    assert registry.url("nothing-like-this").endswith(registry.FALLBACK)


@pytest.mark.parametrize("name,expected", [
    ("Chelsea home jersey M", "jersey-chelsea"),
    ("Man Utd away kit XL", "jersey-manchester-united"),
    ("Malawi Flames jersey", "jersey-malawi"),
    ("Plain jersey kids", "jersey"),
    ("Samsung Galaxy A15 128GB", "samsung"),
    ("Tecno Spark 20", "tecno"),
    ("Toyota Hilux 2015", "toyota"),
    ("Cement 50kg", "cement-bag"),
    ("Solar panel 300W", "solar-panel"),
    ("Engine oil 5L", "motor-oil"),
    ("T-shirt round neck", "tshirt"),
    ("Chimanga 50kg", "food-ear-of-corn"),
    ("Mighty Wanderers jersey", "jersey-mighty-wanderers"),
])
def test_match_product(name, expected):
    assert registry.match_product(name).id == expected


def test_no_partial_word_matches():
    assert registry.match_product("Mighty Tigers jersey").id == "jersey-mighty-tigers"
    assert registry.match_product("Laptop bag") is None or registry.match_product("Laptop bag").id != "tshirt"


def test_every_business_kind_has_a_tile():
    from inventory.business_kinds import BusinessKind

    for value, _label in BusinessKind.choices:
        assert registry.business_tile(value) is not None, value


def test_unverified_teams_render_neutral():
    for t in jerseys.TEAMS:
        svg = jerseys.team_jersey_svg(t)
        assert svg.startswith("<svg")
        if not t.colours_verified:
            assert jerseys.NEUTRAL[0] in svg and "choose kit colours" in svg


def test_jersey_rejects_non_hex_colours():
    svg = jerseys.jersey_svg('red" onload="alert(1)', "url(javascript:x)", "<script>", "#zzzzzz")
    assert "onload" not in svg and "javascript" not in svg and "<script" not in svg


def test_clean_svg_strips_active_content():
    dirty = (b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(1)</script>'
             b'<foreignObject><div/></foreignObject><a href="javascript:x"><rect width="5"/></a>'
             b'<rect width="4" fill="url(http://evil/x)" onclick="x()"/><use href="https://evil/x.svg#a"/>'
             b'<circle r="3" fill="#f00"/></svg>')
    out = clean_svg(dirty).decode()
    for bad in ("script", "onload", "onclick", "foreignObject", "javascript", "evil"):
        assert bad not in out
    assert "circle" in out


def test_clean_svg_refuses_entities():
    with pytest.raises(UnsafeUpload):
        clean_svg(b'<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>')
    with pytest.raises(UnsafeUpload):
        clean_svg(b"not xml at all")


def test_clean_raster_reencodes_and_shrinks():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (3000, 1500), "red").save(buf, "PNG")
    data, ext = clean_raster(buf.getvalue())
    img = Image.open(io.BytesIO(data))
    assert ext == "webp" and max(img.size) == 1024
    with pytest.raises(UnsafeUpload):
        clean_raster(b"GIF89a-not-really")


def test_templatetag_renders_lazy_img():
    from django.template import Context, Template

    html = Template('{% load assets %}{% asset "mpamba" 24 %}|{% product_picture "Arsenal jersey" %}').render(Context())
    assert 'loading="lazy"' in html and "tnm-logo.svg" in html and "jerseys/arsenal.svg" in html


@pytest.mark.django_db
class TestLibraryViews:
    @pytest.fixture
    def client_biz(self, client):
        from inventory.business_kinds import BusinessKind
        from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

        user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
        return setup_authenticated_client(user, business, location), business

    def test_flag_off_is_404(self, client_biz):
        c, _ = client_biz
        assert c.get(reverse("assetlib:library")).status_code == 404

    def test_library_page_and_upload(self, client_biz, settings, tmp_path):
        settings.EMAJINET_ASSET_LIBRARY = True
        settings.MEDIA_ROOT = tmp_path
        c, business = client_biz
        r = c.get(reverse("assetlib:library") + "?q=jersey")
        assert r.status_code == 200 and b"Chelsea jersey" in r.content and b"Jersey maker" in r.content
        from django.core.files.uploadedfile import SimpleUploadedFile

        up = SimpleUploadedFile("logo.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>x</script><rect width="2"/></svg>',
                                content_type="image/svg+xml")
        r = c.post(reverse("assetlib:library"), {"name": "Shop logo", "file": up})
        assert r.status_code == 302
        from assetlib.models import MerchantAsset

        m = MerchantAsset.objects.get(business=business)
        with m.file.open("rb") as fh:
            assert b"script" not in fh.read()
        r = c.get(reverse("assetlib:search") + "?q=airtel")
        assert r.json()["results"][0]["id"] == "airtel-money"

    def test_jersey_endpoint(self, client):
        r = client.get(reverse("assetlib:jersey") + "?p=%23ff0000&pattern=stripes&s=%23000000")
        assert r.status_code == 200 and r["Content-Type"] == "image/svg+xml" and "#ff0000" in r.content.decode()
