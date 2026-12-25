"""Blocklist parser rules (DNS-04) with real-looking fixtures, plus a fuzz test."""
import random

from backend.dns.blocklists import normalize_domain, parse_blocklist, parse_blocklist_rules

ADBLOCK_LIST = r"""[Adblock Plus 2.0]
! Title: Example filters
! see example.org for more, e.g. docs
||ads.example.com^
||tracker.io$important
||pixel.example.net^$all
||cdn.example.com^$third-party
||video.example.com^$script,domain=site.com
||path.example.com/banner.js
||path2.example.com^/ads/
/banner\d+\.gif/
|http://x.example.com/ad.js
example.com##.banner
news.site.com#@#.ad
site.com#?#div:has(.ad)
###sponsored
##.ad-slot
@@||good.example.com^
||good.example.com^
||wild*.example.com^
*.glob.example.org
"""


def test_adblock_fixture_only_pure_domain_rules():
    assert parse_blocklist(ADBLOCK_LIST) == {
        "ads.example.com", "tracker.io", "pixel.example.net", "glob.example.org",
    }
    blocked, exceptions = parse_blocklist_rules(ADBLOCK_LIST)
    assert exceptions == {"good.example.com"}
    assert "example.com" not in blocked and "site.com" not in blocked


def test_hosts_fixture():
    text = (
        "# Title: Hosts\n127.0.0.1 localhost\n127.0.0.1 localhost.localdomain\n"
        "::1 ip6-localhost\n0.0.0.0 0.0.0.0\n"
        "0.0.0.0 ads.example.com  # inline note\n"
        "0.0.0.0 a.example.com b.example.com\n"
        "192.168.1.5 printer.lan.example\n"
        "ads2.example.com#notacomment\n"
        "Last updated: today with words\n"
    )
    assert parse_blocklist(text) == {"ads.example.com", "a.example.com", "b.example.com"}


def test_plain_and_wildcard_lists():
    assert parse_blocklist("a.example.com\r\n*.b.example.com\n  C.Example.COM.  \n\n") == {
        "a.example.com", "b.example.com", "c.example.com"}


def test_long_lines_are_skipped():
    assert parse_blocklist("a.example.com\n" + "x" * 5000 + ".com\n") == {"a.example.com"}


def test_parser_never_raises_and_output_is_valid():
    rng = random.Random(1234)
    alphabet = "ab.-_*|^$@#!/ \té\x00:?=0123456789[]"
    for _ in range(400):
        text = "\n".join(
            "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
            for _ in range(rng.randint(0, 20))
        )
        for domain in parse_blocklist(text):
            assert domain == normalize_domain(domain)
            assert len(domain) <= 253 and "." in domain
            assert all(0 < len(label) <= 63 for label in domain.split("."))
