"""Live Blizzard Auction House client for WoW: Forever rulesets (stdlib only)."""

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

# Canonical ruleset labels accepted by the assistant.
RULESET_ALIASES: dict[str, str] = {
    "normal": "normal",
    "pve": "normal",
    "pvp": "pvp",
    "rp": "rp",
    "roleplay": "rp",
    "rp_normal": "rp",
    "roleplay_normal": "rp",
    "rp-normal": "rp",
    "rp_pvp": "rp_pvp",
    "pvp_rp": "rp_pvp",
    "pvp_roleplay": "rp_pvp",
    "roleplay_pvp": "rp_pvp",
    "rp-pvp": "rp_pvp",
}

DEFAULT_RULESET_IDS: dict[str, int] = {
    "pvp": 1,
    "normal": 2,
    "rp": 3,
    "rp_pvp": 15,
}

DEFAULT_REGION = "us"
DEFAULT_LOCALE = "es_MX"
DEFAULT_CACHE_TTL_S = 300.0
DEFAULT_TIMEOUT_S = 15.0


@dataclass(frozen=True)
class RulesetAuctionSummary:
    """Aggregated auction house snapshot for a single item ID in a ruleset."""

    item_id: int
    ruleset: str
    ruleset_id: int
    region: str
    listings_count: int
    total_quantity: int
    min_buyout_copper: int | None
    avg_buyout_copper: int | None
    fetched_at_epoch: float


def format_wow_currency(copper: int | None) -> str:
    """Format copper integer into WoW 'Xg Ys Zc' notation."""
    if copper is None:
        return "sin precio de compra directa"
    gold, rem = divmod(copper, 10_000)
    silver, c = divmod(rem, 100)
    parts: list[str] = []
    if gold:
        parts.append(f"{gold}g")
    if silver or gold:
        parts.append(f"{silver}s")
    parts.append(f"{c}c")
    return " ".join(parts)


def _error(error_code: str, message: str, suggestion: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": error_code,
        "message": message,
        "suggestion": suggestion,
    }


def normalize_ruleset(raw: str) -> str | None:
    """Normalize user-supplied ruleset names to normal/pvp/rp/rp_pvp."""
    key = raw.strip().casefold().replace(" ", "_")
    return RULESET_ALIASES.get(key)


class BlizzardForeverAuctionClient:
    """OAuth2 client for WoW: Forever dynamic ruleset auction house endpoints."""

    def __init__(
            self,
            *,
            client_id: str | None = None,
            client_secret: str | None = None,
            region: str = DEFAULT_REGION,
            locale: str = DEFAULT_LOCALE,
            cache_ttl_s: float = DEFAULT_CACHE_TTL_S,
            timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.client_id = client_id if client_id is not None else os.getenv("BLIZZARD_CLIENT_ID")
        self.client_secret = (
            client_secret if client_secret is not None else os.getenv("BLIZZARD_CLIENT_SECRET")
        )
        self.region = region.strip().casefold() or DEFAULT_REGION
        self.locale = locale.strip() or DEFAULT_LOCALE
        self.cache_ttl_s = cache_ttl_s
        self.timeout_s = timeout_s

        self._token: str | None = None
        self._token_expires_at: float = 0.0
        self._ruleset_ids: dict[str, int] = {}
        self._auction_cache: dict[int, tuple[float, list[dict[str, Any]]]] = {}

    @property
    def namespace(self) -> str:
        """Return Blizzard dynamic namespace for WoW: Forever."""
        return f"dynamic-forever-{self.region}"

    def _has_credentials(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _get_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_expires_at - 60:
            return self._token
        if not self.client_id or not self.client_secret:
            raise RuntimeError("missing_blizzard_credentials")

        basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode("ascii")
        url = f"https://{self.region}.battle.net/oauth/token"
        body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode("ascii")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self._token = str(payload["access_token"])
        expires_in = float(payload.get("expires_in", 3600))
        self._token_expires_at = now + expires_in
        return self._token

    def _api_get(self, path: str) -> dict[str, Any]:
        token = self._get_token()
        query = urllib.parse.urlencode({"namespace": self.namespace, "locale": self.locale})
        url = f"https://{self.region}.api.blizzard.com{path}?{query}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            data: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
            return data

    def resolve_ruleset_id(self, ruleset: str) -> int | None:
        """Resolve canonical ruleset (normal/pvp/rp/rp_pvp) to Blizzard ruleset_id."""
        canonical = normalize_ruleset(ruleset)
        if canonical is None:
            return None

        env_key = f"WOW_FOREVER_RULESET_ID_{canonical.upper()}"
        env_val = os.getenv(env_key)
        if env_val and env_val.isdigit():
            return int(env_val)

        if canonical in self._ruleset_ids:
            return self._ruleset_ids[canonical]

        index_data = self._api_get("/data/wow/ruleset/index")
        for entry in index_data.get("rulesets", []):
            rid = entry.get("id")
            name = str(entry.get("name", "")).casefold()
            if not isinstance(rid, int):
                continue
            if "rp" in name and "pvp" in name:
                self._ruleset_ids["rp_pvp"] = rid
            elif "rp" in name or "roleplay" in name:
                self._ruleset_ids["rp"] = rid
            elif "pvp" in name:
                self._ruleset_ids["pvp"] = rid
            elif "normal" in name or "pve" in name:
                self._ruleset_ids["normal"] = rid
        return self._ruleset_ids.get(canonical) or DEFAULT_RULESET_IDS.get(canonical)

    def fetch_ruleset_auctions(self, ruleset_id: int) -> list[dict[str, Any]]:
        """Fetch and cache raw auction listings for a given ruleset ID."""
        now = time.time()
        cached = self._auction_cache.get(ruleset_id)
        if cached and now - cached[0] < self.cache_ttl_s:
            return cached[1]

        index_data = self._api_get(f"/data/wow/ruleset/{ruleset_id}/auctions/")
        entries = list(index_data.get("auctions", []))
        if not entries:
            self._auction_cache[ruleset_id] = (now, [])
            return []

        if "item" not in entries[0] and "id" in entries[0]:
            all_listings: list[dict[str, Any]] = []
            for entry in entries:
                ah_id = entry.get("id")
                if not isinstance(ah_id, int):
                    continue
                detail = self._api_get(f"/data/wow/ruleset/{ruleset_id}/auctions/{ah_id}")
                all_listings.extend(detail.get("auctions", []))
            self._auction_cache[ruleset_id] = (now, all_listings)
            return all_listings

        self._auction_cache[ruleset_id] = (now, entries)
        return entries

    def get_item_price_summary(self, item_id: int, ruleset: str) -> dict[str, Any]:
        """Return min/avg buyout price and total quantity for an item in a ruleset."""
        canonical = normalize_ruleset(ruleset)
        if canonical is None:
            return _error(
                "invalid_ruleset",
                f"Ruleset no válido: '{ruleset}'.",
                "Usa uno de: normal, pvp, rp (roleplay normal), rp_pvp (roleplay pvp).",
            )
        if not self._has_credentials():
            return _error(
                "missing_blizzard_credentials",
                "Faltan BLIZZARD_CLIENT_ID y/o BLIZZARD_CLIENT_SECRET en el entorno.",
                "Crea credenciales gratuitas en https://develop.battle.net/ y defínelas en .env.",
            )

        try:
            ruleset_id = self.resolve_ruleset_id(canonical)
            if ruleset_id is None:
                return _error(
                    "ruleset_not_found",
                    f"No se encontró un ruleset_id para '{canonical}' en {self.namespace}.",
                    f"Define WOW_FOREVER_RULESET_ID_{canonical.upper()} en tu entorno si aplica.",
                )
            auctions = self.fetch_ruleset_auctions(ruleset_id)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            return _error(
                "blizzard_api_error",
                f"{type(exc).__name__}: {exc}",
                "Revisa tus credenciales de Blizzard, la región o el estado de la API.",
            )

        matching_unit_prices: list[int] = []
        total_qty = 0
        listings = 0
        for row in auctions:
            item = row.get("item", {})
            if item.get("id") != item_id:
                continue
            qty = int(row.get("quantity", 1))
            total_qty += qty
            listings += 1
            unit_price = row.get("unit_price")
            buyout = row.get("buyout")
            if isinstance(unit_price, int) and unit_price > 0:
                matching_unit_prices.append(unit_price)
            elif isinstance(buyout, int) and buyout > 0 and qty > 0:
                matching_unit_prices.append(buyout // qty)

        if listings == 0:
            return {
                "ok": True,
                "found": False,
                "item_id": item_id,
                "ruleset": canonical,
                "ruleset_id": ruleset_id,
                "region": self.region,
                "message": f"No hay subastas activas para el ítem {item_id} en '{canonical}'.",
            }

        min_price = min(matching_unit_prices) if matching_unit_prices else None
        avg_price = (
            sum(matching_unit_prices) // len(matching_unit_prices) if matching_unit_prices else None
        )
        return {
            "ok": True,
            "found": True,
            "item_id": item_id,
            "ruleset": canonical,
            "ruleset_id": ruleset_id,
            "region": self.region,
            "listings_count": listings,
            "total_quantity": total_qty,
            "min_buyout_copper": min_price,
            "min_buyout_formatted": format_wow_currency(min_price),
            "avg_buyout_copper": avg_price,
            "avg_buyout_formatted": format_wow_currency(avg_price),
            "fetched_at_epoch": time.time(),
        }

    def _search_items_raw(
            self, query: str, locale: str, limit: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        try:
            token = self._get_token()
            field = f"name.{locale}"
            params = urlencode(
                {
                    "namespace": f"static-forever-{self.region}",
                    field: query,
                    "orderby": "id",
                    "_page": "1",
                    "_pageSize": "100",
                }
            )
            url = f"https://{self.region}.api.blizzard.com/data/wow/search/item?{params}"
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return [], _error(
                "blizzard_api_error",
                f"{type(exc).__name__}: {exc}",
                "Revisa tus credenciales de Blizzard, la región o el estado de la API.",
            )

        q_lower = query.casefold()
        matches: list[tuple[int, dict[str, Any]]] = []
        for entry in payload.get("results", []):
            data = entry.get("data", {})
            item_id = data.get("id")
            if not isinstance(item_id, int):
                continue
            names = data.get("name", {})
            display_name = (
                    names.get(locale)
                    or names.get("es_ES")
                    or names.get("en_US")
                    or f"Item {item_id}"
            )
            n_lower = str(display_name).casefold()
            if n_lower == q_lower:
                rank = 0
            elif q_lower in n_lower:
                rank = 1
            else:
                continue
            item_class = (data.get("item_class") or {}).get("name") or {}
            quality = (data.get("quality") or {}).get("type", "")
            matches.append(
                (
                    rank,
                    {
                        "id": item_id,
                        "name": display_name,
                        "quality": quality,
                        "class": (
                                item_class.get(locale)
                                or item_class.get("es_ES")
                                or item_class.get("en_US")
                                or ""
                        ),
                    },
                )
            )

        matches.sort(key=lambda pair: (pair[0], pair[1]["id"]))
        return [item for _, item in matches[:limit]], None

    def search_items_by_name(
            self, query: str, locale: str = "es_MX", limit: int = 10
    ) -> dict[str, Any]:
        """Search items in Blizzard static-forever-us namespace by name."""
        cleaned = query.strip()
        if not cleaned:
            return _error(
                "empty_query",
                "Falta el nombre del ítem a buscar.",
                "Ingresa un nombre en español o inglés (ej. 'Loto negro').",
            )

        items, err = self._search_items_raw(cleaned, locale, limit)
        if err is not None:
            return err

        used_locale = locale
        if not items and locale != "en_US":
            fallback_items, fallback_err = self._search_items_raw(cleaned, "en_US", limit)
            if fallback_err is None and fallback_items:
                items = fallback_items
                used_locale = "en_US"

        return {
            "ok": True,
            "query": cleaned,
            "locale": used_locale,
            "items": items,
        }


def make_auction_price_tool(
        client: BlizzardForeverAuctionClient | None = None,
) -> Any:
    """Create a Harness ToolSpec adapter for querying live WoW: Forever AH prices."""
    active_client = client if client is not None else BlizzardForeverAuctionClient()

    def handler(args: Mapping[str, Any]) -> dict[str, Any]:
        raw_item_id = args.get("item_id")
        if isinstance(raw_item_id, bool) or not isinstance(raw_item_id, int) or raw_item_id <= 0:
            return _error(
                "invalid_item_id",
                "El parámetro 'item_id' debe ser un entero positivo.",
                "Obtén primero el item_id real desde Azeroth DB.",
            )
        raw_ruleset = args.get("ruleset")
        if not isinstance(raw_ruleset, str) or not raw_ruleset.strip():
            return _error(
                "invalid_ruleset",
                "Falta el parámetro 'ruleset'.",
                "Especifica uno de: normal, pvp, rp, rp_pvp.",
            )
        return active_client.get_item_price_summary(item_id=raw_item_id, ruleset=raw_ruleset)

    return handler