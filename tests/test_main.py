from mmgame.__main__ import TUNNEL_URL


def test_finds_tunnel_url_in_cloudflared_output():
    line = "2026-12-06T01:00:00Z INF |  https://quiet-river-example-words.trycloudflare.com                    |"
    assert TUNNEL_URL.search(line).group(0) == "https://quiet-river-example-words.trycloudflare.com"
    assert TUNNEL_URL.search("INF Requesting new quick Tunnel on trycloudflare.com...") is None
