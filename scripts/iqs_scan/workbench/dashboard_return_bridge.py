"""Cross-workspace return mapping verification (CROSS-ID-DASHBOARD-RETURN).

The Dashboard may hand this owner an absolute loopback company return that
names ITS business entity, while this owner composes the link for its own
r25 research entity. The two workspaces mint different identifiers for the
same issuer+listing, so entity-ID equality cannot authenticate that return
and the B03 cross-scope rule collapses it. What CAN authenticate it is the
identity the StockWiki owner publishes: both workspaces must resolve the two
entities to the SAME issuer coordinates and listing credentials, both
verified and actively listed. Only then is the original business return
address confirmed; every other outcome keeps the readable result untouched
and degrades the return hop alone.

This module is deliberately narrow: read-only ``resolve`` calls against the
public ``dashboard_identity_bridge_cli.py`` of the configured StockWiki
release, one per workspace, then a strict comparison. It reads no database
itself, performs no writes, caches nothing and never takes a path from
request JSON - workspace roots come from deployment config only, and the
entity/listing ids handed over are the same bounded identifiers the link
boundary already accepts. A research subject (`analysis_subject_id`) riding
on the return URL is the Dashboard's own scope key: it is kept verbatim and
is not part of the issuer identity check.
"""

from __future__ import annotations

import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ..foundation.api import DEFAULT_SETTINGS
from ._background_process import run_background
from .dashboard_iqs_link import safe_entity_id
from .dashboard_json import decode_owner_json
from .dashboard_owner import (
    OWNER_RESPONSE_LIMIT,
    TIMEOUT_SECONDS_MAX,
    owner_environment,
    valid_timeout_seconds,
)

BRIDGE_CLI = "dashboard_identity_bridge_cli.py"
BRIDGE_SCHEMA = "stockwiki.dashboard_identity/1"

# The named degradation reasons. Every refusal keeps the entity payload,
# history and observations readable; only the return hop is downgraded, and
# the reason travels in operator evidence, never into the frozen IQSLink
# (which is `additionalProperties: false`).
REASON_NOT_CONFIGURED = "return_bridge_not_configured"
REASON_UNAVAILABLE = "return_bridge_unavailable"
REASON_R25_UNRESOLVED = "r25_identity_unresolved"
REASON_R25_UNVERIFIED = "r25_identity_unverified"
REASON_R25_NO_ACTIVE_LISTING = "r25_active_listing_missing"
REASON_BUSINESS_UNRESOLVED = "business_identity_unresolved"
REASON_BUSINESS_UNVERIFIED = "business_identity_unverified"
REASON_BUSINESS_LISTING_UNSELECTED = "business_listing_unselected"
REASON_COORDINATES_MISMATCH = "listing_coordinates_mismatch"
REASON_NAME_MISMATCH = "issuer_name_mismatch"


def parse_return_scope(return_to):
    """The business scope named by an absolute company return URL, else None.

    Only meaningful on a value that already passed `safe_return_to`'s absolute
    form: exact loopback authority, exact `/company/...` route, bounded query
    keys. This re-derives the scope independently so the verifier never trusts
    a parsed representation from another layer.
    """
    if not isinstance(return_to, str):
        return None
    parsed = urlsplit(return_to)
    segments = parsed.path.split("/")
    # /company/<ENT>[/<tab>]: the entity segment is index 2.
    if len(segments) < 3 or segments[0] or segments[1] != "company":
        return None
    entity_id = safe_entity_id(segments[2])
    if not entity_id:
        return None
    listing_id = subject_id = None
    query = parse_qs(parsed.query, keep_blank_values=True)
    values = query.get("listing_id")
    if values:
        listing_id = safe_entity_id(values[-1]) or None
    values = query.get("analysis_subject_id")
    if values:
        subject_id = safe_entity_id(values[-1]) or None
    return {"entity_id": entity_id, "listing_id": listing_id, "analysis_subject_id": subject_id}


_HK_MARKETS = frozenset({"HK", "HKEX", "HKG"})
_CN_MARKETS = frozenset({"CN", "CN-A", "CNA", "SH", "SZ", "BJ"})
_CN_SUFFIXES = (".SH", ".SZ", ".SS", ".BJ")


def _normalize_ticker(market: str, ticker: str) -> str:
    text = ticker.strip().upper()
    code = market.strip().upper()
    if code in _HK_MARKETS and text.endswith(".HK") and text[:-3].isdigit():
        return text[:-3].zfill(5)
    if code in _CN_MARKETS:
        for suffix in _CN_SUFFIXES:
            if text.endswith(suffix) and text[: -len(suffix)].isdigit():
                return text[: -len(suffix)].zfill(6)
    if text.isdigit():
        if code in _HK_MARKETS:
            return text.zfill(5)
        if code in _CN_MARKETS:
            return text.zfill(6)
    return text


def _listing_coordinates(listing):
    """The comparable identity of one listing row, or None when incomplete."""
    if not isinstance(listing, dict):
        return None
    fields = tuple(listing.get(key) for key in ("market", "exchange_mic", "ticker", "currency"))
    if any(not isinstance(field, str) or not field.strip() for field in fields):
        return None
    market, mic, ticker, currency = (field.strip().upper() for field in fields)
    return (market, mic, _normalize_ticker(market, ticker), currency)


def _active_coordinates(entity):
    """{(market, exchange_mic, ticker, currency): listing_id} for active listings."""
    coordinates = {}
    listings = entity.get("listings") if isinstance(entity, dict) else None
    if isinstance(listings, list):
        for listing in listings:
            if not isinstance(listing, dict) or listing.get("listing_status") != "active":
                continue
            keys = _listing_coordinates(listing)
            if keys is not None:
                coordinates[keys] = listing.get("listing_id")
    return coordinates


_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)
_LEGAL_SUFFIX_RE = re.compile(
    r"(?:股份有限公司|有限责任公司|集团控股有限公司|控股有限公司|集团有限公司|有限公司|集团|控股"
    r"|incorporated|corporation|holdings|holding|limited|company|group|corp|inc|ltd|co|plc|llc|nv|ag|se|sa|as)\b",
    re.IGNORECASE,
)


def _canonical_name(entity):
    name = entity.get("canonical_name") if isinstance(entity, dict) else None
    return unicodedata.normalize("NFKC", name).strip() if isinstance(name, str) and name.strip() else None


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def _fold_issuer_name(name: str) -> str:
    return _NON_WORD_RE.sub("", unicodedata.normalize("NFKC", name).casefold())


def _core_issuer_name(name: str) -> str:
    stripped = _LEGAL_SUFFIX_RE.sub(" ", unicodedata.normalize("NFKC", name))
    return _NON_WORD_RE.sub("", stripped.casefold())


def _names_compatible(left: str | None, right: str | None) -> bool:
    """Accept equal, case/punctuation-folded, CN/EN cross-script, or legal-suffix variants."""
    if not left or not right:
        return False
    if left == right:
        return True
    if _fold_issuer_name(left) == _fold_issuer_name(right):
        return True
    # Active (market, exchange_mic, ticker, currency) already matched on verified
    # entities: tolerate CN vs EN canonical_name formatting across workspaces.
    if _has_cjk(left) != _has_cjk(right):
        return True
    left_core = _core_issuer_name(left)
    right_core = _core_issuer_name(right)
    if left_core and right_core and (left_core in right_core or right_core in left_core):
        return True
    return False


def _identity_state(entity):
    state = entity.get("identity_state") if isinstance(entity, dict) else None
    return state if isinstance(state, str) else None


def _resolved_entity(reply, reason_unresolved):
    """The verified entity payload of one bridge resolve reply, else (None, reason)."""
    if not isinstance(reply, dict) or reply.get("resolution_status") != "resolved":
        return None, reason_unresolved
    entity = reply.get("entity")
    if not isinstance(entity, dict):
        return None, reason_unresolved
    if _identity_state(entity) != "verified":
        return None, (REASON_R25_UNVERIFIED if reason_unresolved == REASON_R25_UNRESOLVED
                      else REASON_BUSINESS_UNVERIFIED)
    return entity, None


class ReturnBridge:
    """Read-only dual-workspace identity verifier for cross-ID company returns."""

    def __init__(self, config, runner=None):
        if not isinstance(config, dict):
            raise ValueError("return bridge config must be an object")
        self.config = dict(config)
        self._runner = runner

    # -- one workspace resolve ------------------------------------------------

    def _resolve(self, workspace_root, entity_id, listing_id=None):
        """One public bridge resolve; (reply, error_code). Never raises."""
        config = self.config
        code_root = Path(config["stockwiki_root"])
        cli = code_root / BRIDGE_CLI
        if not cli.is_file():
            return None, "bridge_cli_missing"
        executable = Path(config["stockwiki_python"])
        if not executable.is_file():
            return None, "bridge_python_missing"
        default_timeout = DEFAULT_SETTINGS.owner_default_timeout_seconds
        timeout = config.get("timeout_seconds", default_timeout)
        if not valid_timeout_seconds(timeout):
            timeout = default_timeout
        timeout = min(float(timeout), float(TIMEOUT_SECONDS_MAX))
        command = [str(executable), "-B", "-X", "utf8", str(cli), "resolve",
                   "--entity-id", entity_id, "--root", str(workspace_root)]
        if listing_id:
            command.extend(("--listing-id", listing_id))
        try:
            result = run_background(command, runner=self._runner, cwd=str(code_root),
                                    capture_output=True, text=True, encoding="utf-8",
                                    errors="strict", timeout=timeout, env=owner_environment())
        except subprocess.TimeoutExpired:
            return None, "bridge_timeout"
        except (OSError, ValueError, UnicodeError):
            return None, "bridge_process_unavailable"
        if len(result.stdout.encode("utf-8", "replace")) > OWNER_RESPONSE_LIMIT:
            return None, "bridge_response_too_large"
        if result.returncode != 0:
            return None, "bridge_refused"
        try:
            reply = decode_owner_json(result.stdout)
        except ValueError:
            return None, "bridge_response_invalid"
        if not isinstance(reply, dict) or reply.get("schema_version") != BRIDGE_SCHEMA:
            return None, "bridge_response_invalid"
        return reply, None

    # -- the mapping check ----------------------------------------------------

    def verify(self, r25_entity_id, return_to):
        """Confirm `return_to` names the same issuer+listing as `r25_entity_id`.

        Returns ``{"confirmed": bool, "reason": str|None, "detail": {...}}`` and
        never raises: every non-confirmation keeps the readable payload intact
        and only degrades the return hop.
        """
        detail: dict = {}
        config = self.config
        business_root = config.get("return_bridge_workspace_root")
        owner_root = config.get("workspace_root")
        if (not isinstance(business_root, str) or not business_root
                or not isinstance(owner_root, str) or not owner_root
                or not config.get("stockwiki_root") or not config.get("stockwiki_python")):
            return {"confirmed": False, "reason": REASON_NOT_CONFIGURED, "detail": detail}
        scope = parse_return_scope(return_to)
        if scope is None:
            return {"confirmed": False, "reason": REASON_BUSINESS_UNRESOLVED, "detail": detail}
        detail.update({"business_entity_id": scope["entity_id"],
                       "business_listing_id": scope["listing_id"],
                       "analysis_subject_id": scope["analysis_subject_id"]})
        # Side 1 - this owner's r25 workspace: the entity the link composes.
        reply, error = self._resolve(owner_root, r25_entity_id)
        if error is not None:
            # A bridge REFUSAL (exit 2) is the owner answering "no such
            # identity"; only transport-level failures are `unavailable`.
            reason = REASON_R25_UNRESOLVED if error == "bridge_refused" else REASON_UNAVAILABLE
            return {"confirmed": False, "reason": reason, "detail": {**detail, "bridge_error": error}}
        r25_entity, reason = _resolved_entity(reply, REASON_R25_UNRESOLVED)
        if r25_entity is None:
            return {"confirmed": False, "reason": reason, "detail": detail}
        r25_coordinates = _active_coordinates(r25_entity)
        if not r25_coordinates:
            return {"confirmed": False, "reason": REASON_R25_NO_ACTIVE_LISTING, "detail": detail}
        detail["r25_entity_id"] = r25_entity_id
        detail["r25_listing_ids"] = sorted(str(value) for value in r25_coordinates.values() if value)
        detail["r25_lookup_receipt_sha256"] = reply.get("lookup_receipt_sha256")
        # Side 2 - the Dashboard's business workspace: the entity/listing the
        # return address names. An explicit listing_id must be the selected one.
        reply, error = self._resolve(business_root, scope["entity_id"], scope["listing_id"])
        if error is not None:
            reason = REASON_BUSINESS_UNRESOLVED if error == "bridge_refused" else REASON_UNAVAILABLE
            return {"confirmed": False, "reason": reason, "detail": {**detail, "bridge_error": error}}
        business_entity, reason = _resolved_entity(reply, REASON_BUSINESS_UNRESOLVED)
        if business_entity is None:
            return {"confirmed": False, "reason": reason, "detail": detail}
        if scope["listing_id"]:
            if business_entity.get("listing_scope") != "explicit_listing_selected" or business_entity.get(
                    "selected_listing_id") != scope["listing_id"]:
                return {"confirmed": False, "reason": REASON_BUSINESS_LISTING_UNSELECTED, "detail": detail}
        business_coordinates = _active_coordinates(business_entity)
        selected = business_entity.get("selected_listing_id")
        selected_keys = [keys for keys, listing in business_coordinates.items()
                         if listing is not None and listing == selected] if selected else []
        if not selected_keys:
            return {"confirmed": False, "reason": REASON_BUSINESS_LISTING_UNSELECTED, "detail": detail}
        detail["business_lookup_receipt_sha256"] = reply.get("lookup_receipt_sha256")
        # Same issuer+listing: one active business listing must carry exactly
        # the coordinates of one active r25 listing, under the same NFKC name.
        matched = next((keys for keys in selected_keys if keys in r25_coordinates), None)
        if matched is None:
            return {"confirmed": False, "reason": REASON_COORDINATES_MISMATCH, "detail": detail}
        r25_name = _canonical_name(r25_entity)
        business_name = _canonical_name(business_entity)
        if not _names_compatible(r25_name, business_name):
            return {"confirmed": False, "reason": REASON_NAME_MISMATCH, "detail": detail}
        detail["confirmed_listing_coordinates"] = list(matched)
        detail["r25_listing_id"] = r25_coordinates[matched]
        return {"confirmed": True, "reason": None, "detail": detail}
