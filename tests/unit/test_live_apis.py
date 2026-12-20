from __future__ import annotations

from unittest.mock import patch

import pytest

from wow_forever_factory.tools.blizzard_ah import (
    BlizzardForeverAuctionClient,
    format_wow_currency,
    normalize_ruleset,
)


@pytest.mark.parametrize(
    ("copper", "expected"),
    [
        (None, "sin precio de compra directa"),
        (0, "0c"),
        (25, "25c"),
        (125, "1s 25c"),
        (10000, "1g 0s 0c"),
        (12345, "1g 23s 45c"),
    ],
)
def test_format_wow_currency(copper: int | None, expected: str) -> None:
    assert format_wow_currency(copper) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("normal", "normal"),
        ("PvE", "normal"),
        ("pvp", "pvp"),
        ("rp", "rp"),
        ("rp-pvp", "rp_pvp"),
        ("rp_pvp", "rp_pvp"),
        ("desconocido", None),
    ],
)
def test_normalize_ruleset(raw: str, expected: str | None) -> None:
    assert normalize_ruleset(raw) == expected


def test_resolve_ruleset_id_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WOW_FOREVER_RULESET_ID_NORMAL", "2")
    monkeypatch.setenv("WOW_FOREVER_RULESET_ID_PVP", "1")
    client = BlizzardForeverAuctionClient(client_id="fake", client_secret="fake")

    assert client.resolve_ruleset_id("normal") == 2
    assert client.resolve_ruleset_id("pvp") == 1
    assert client.resolve_ruleset_id("invalid") is None


def test_fetch_ruleset_auctions_flattens_nested_houses_and_caches() -> None:
    client = BlizzardForeverAuctionClient(
        client_id="fake", client_secret="fake", cache_ttl_s=300
    )

    def fake_api_get(path: str) -> dict:
        if path == "/data/wow/ruleset/2/auctions/":
            return {
                "auctions": [
                    {"id": 110, "name": "Casa de subastas: Alianza"},
                    {"id": 113, "name": "Casa de subastas: Horda"},
                ]
            }
        if path == "/data/wow/ruleset/2/auctions/110":
            return {
                "auctions": [
                    {"id": 1, "item": {"id": 11287}, "buyout": 2435, "quantity": 1}
                ]
            }
        if path == "/data/wow/ruleset/2/auctions/113":
            return {
                "auctions": [
                    {"id": 2, "item": {"id": 11287}, "buyout": 125, "quantity": 1}
                ]
            }
        raise AssertionError(f"Ruta inesperada: {path}")

    with patch.object(client, "_api_get", side_effect=fake_api_get) as mock_get:
        first = client.fetch_ruleset_auctions(2)
        second = client.fetch_ruleset_auctions(2)

    assert len(first) == 2
    assert second == first
    # Solo 3 llamadas (1 índice + 2 casas); la segunda llamada salió de caché
    assert mock_get.call_count == 3


def test_get_item_price_summary_found_and_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WOW_FOREVER_RULESET_ID_NORMAL", "2")
    client = BlizzardForeverAuctionClient(client_id="fake", client_secret="fake")

    sample_listings = [
        {"id": 1, "item": {"id": 11287}, "buyout": 125, "quantity": 1},
        {"id": 2, "item": {"id": 11287}, "buyout": 275, "quantity": 1},
        {"id": 3, "item": {"id": 99999}, "buyout": 500, "quantity": 1},
    ]

    with patch.object(client, "fetch_ruleset_auctions", return_value=sample_listings):
        found = client.get_item_price_summary(11287, "normal")
        not_found = client.get_item_price_summary(13468, "normal")

    assert found["ok"] is True
    assert found["found"] is True
    assert found["item_id"] == 11287
    assert found["ruleset"] == "normal"
    assert found["ruleset_id"] == 2
    assert found["listings_count"] == 2
    assert found["total_quantity"] == 2
    assert found["min_buyout_copper"] == 125
    assert found["min_buyout_formatted"] == "1s 25c"
    assert found["avg_buyout_copper"] == 200
    assert found["avg_buyout_formatted"] == "2s 0c"

    assert not_found["ok"] is True
    assert not_found["found"] is False
    assert not_found["item_id"] == 13468


# --- Tests con mocks para azeroth_db.py ---

from wow_forever_factory.tools.azeroth_db import (  # noqa: E402
    _extract_mcp_json,
    get_forever_entity_tool,
    search_forever_db_tool,
)


def test_extract_mcp_json_parses_text_payload() -> None:
    mcp_result = {
        "content": [
            {
                "type": "text",
                "text": '{"locale": "esES", "entries": [{"name": "Loto negro"}]}',
            }
        ]
    }
    parsed = _extract_mcp_json(mcp_result)
    assert parsed["locale"] == "esES"
    assert parsed["entries"][0]["name"] == "Loto negro"


def test_search_forever_db_tool_mocked_found_and_empty() -> None:
    with patch(
        "wow_forever_factory.tools.azeroth_db.call_mcp_tool",
        return_value={
            "ok": True,
            "tool": "search",
            "data": {
                "locale": "esES",
                "entries": [{"name": "Hojaplata", "kind": "item", "slug": "hojaplata"}],
                "nextOffset": None,
            },
        },
    ) as mock_call:
        res = search_forever_db_tool({"query": "Hojaplata", "locale": "esES"})

    assert res["ok"] is True
    assert res["data"]["entries"][0]["name"] == "Hojaplata"
    mock_call.assert_called_once()


def test_get_forever_entity_tool_mocked() -> None:
    with (
        patch(
            "wow_forever_factory.tools.azeroth_db.fetch_forever_markdown",
            return_value={
                "ok": True,
                "tool": "get_entity_md",
                "data": {
                    "url": "https://azeroth.wiki/es/forever/objetos/loto-negro",
                    "markdown_url": "https://azeroth.wiki/es/forever/objetos/loto-negro.md",
                    "markdown": "# Black Lotus",
                },
            },
        ) as mock_md,
        patch("wow_forever_factory.tools.azeroth_db.call_mcp_tool") as mock_mcp,
    ):
        res = get_forever_entity_tool({"path": "/es/forever/objetos/loto-negro"})

    assert res["ok"] is True
    assert res["tool"] == "get_entity_md"
    assert "markdown" in res["data"]
    mock_md.assert_called_once_with("/es/forever/objetos/loto-negro")
    mock_mcp.assert_not_called()