"""Request-bound company and identity-link public projections."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

from . import dashboard_company_projection as projection
from .dashboard_configuration import ProductError
from .dashboard_iqs_link import (
    FALLBACK_RETURN,
    capability,
    company_return_entity,
    safe_absolute_company_return,
    safe_entity_id,
)

_LOGGER = logging.getLogger(__name__)

def pin_company_result_route(iqs_link, snapshot):
    """Attach one validated owner snapshot's exact identity and scope to results."""
    routes = iqs_link.get('routes') if isinstance(iqs_link, dict) else None
    route = routes.get('results') if isinstance(routes, dict) else None
    result_id = snapshot.get('result_id') if isinstance(snapshot, dict) else None
    if not isinstance(route, str) or not isinstance(result_id, str) or not result_id:
        return iqs_link
    parts = urlsplit(route)
    route_path, _, route_query = parts.fragment.partition('?')
    params = parse_qs(route_query, keep_blank_values=True)
    params['result_id'] = [result_id]
    listing_id = snapshot.get('listing_id')
    if isinstance(listing_id, str) and listing_id:
        params['listing'] = [listing_id]
    subject_id = snapshot.get('analysis_subject_id')
    if isinstance(subject_id, str) and subject_id:
        params['subject'] = [subject_id]
        supported = iqs_link.get('supported_context')
        if isinstance(supported, list) and 'subject' not in supported:
            # The result page enforces exact subject scope from this pinned
            # owner snapshot even if legacy observation history has no subject.
            supported.append('subject')
    fragment = route_path + '?' + urlencode(params, doseq=True)
    routes['results'] = parts._replace(fragment=fragment).geturl()
    return iqs_link


class AssessmentViews:
    def __init__(self, *, owner, company_results, return_bridge, origin, record_failure, ui_served=True):
        self._owner = owner
        self._company_results = company_results
        self._return_bridge = return_bridge
        self._origin = origin if ui_served else None
        self._ui_served = bool(ui_served)
        self._record_failure = record_failure

    @staticmethod
    def _is_formal_scored_observation(row):
        """True only for a published, scored (non-`fact`) observation row.

        The owner's `history` returns raw SQLite rows. `response_kind` is NOT a
        column on `quick_scan_observation`; it lives at
        `payload.answer.response_kind` (see `dashboard_owner.py`, which reads it
        the same way). Reading a top-level key here would silently never match,
        so the nested location is authoritative and the flat one is only a
        fallback for a future projection that flattens it.
        """
        if not isinstance(row, dict):
            return False
        if row.get('publication_status') != 'published':
            return False
        answer = (row.get('payload') or {}).get('answer') if isinstance(row.get('payload'), dict) else None
        kind = answer.get('response_kind') if isinstance(answer, dict) else None
        if kind is None:
            kind = row.get('response_kind')
        return kind != 'fact'

    def _confirm_return_mapping(self, entity_id, return_to):
        """True only when StockWiki verifies the cross-workspace issuer+listing.

        Every failure mode - unconfigured bridge, unreadable workspace,
        unresolved identity, mismatched listing - degrades to False so the
        readable entity payload, history and observations survive and only the
        return hop falls back. Never raises.
        """
        try:
            verdict = self._return_bridge().verify(entity_id, return_to)
        except Exception as error:
            _LOGGER.debug("Return bridge verification failed for %s", entity_id, exc_info=True)
            self._record_failure(error, "owner.return.verify")
            return False
        return verdict.get('confirmed') is True

    def _read_owner_history(self, entity_id):
        """Read history in either the request thread or the prefetch worker."""
        return self._owner().history(entity_id)

    def prefetch_entity_link_context(self, entity_id, return_to):
        """Start the independent reads the entity link declaration needs.

        The Dashboard reads this owner over HTTP with a per-request deadline;
        the owner entity read, the owner history read and the two identity
        bridge resolves are all independent subprocess reads, and running
        them serially can exceed that deadline. The prefetch moves the
        history read (and, for a cross-workspace return, the mapping check)
        onto threads so `iqs_link` only joins finished work. It changes no
        decision: every future computes exactly what the serial path reads.
        """
        entity_id = safe_entity_id(entity_id)
        if not (entity_id and self._origin):
            return None
        pool = ThreadPoolExecutor(max_workers=3)
        prefetch = {'pool': pool, 'history': pool.submit(self._read_owner_history, entity_id)}
        # Only the one absolute cross-workspace form may cost a mapping check;
        # the same gate `iqs_link` applies before it would call the bridge.
        if (return_to and company_return_entity(return_to) not in (None, entity_id)
                and safe_absolute_company_return(return_to)):
            prefetch['mapping'] = pool.submit(self._confirm_return_mapping, entity_id, return_to)
        return prefetch

    def iqs_link(self, entity_id, return_to, prefetch=None):
        """G-IQS-01: publish the frozen IQSLink for the current owner state.

        Only an explicitly configured loopback Dashboard origin is used, so no
        port is ever hardcoded. The observation context is advertised only when
        the owner can actually address a formal observation for THIS entity.

        SCOPING (review REV2-02): the frozen `IQSLink` has no field naming the
        entity it describes, yet `observation` is decided per entity. The DTO is
        therefore ENTITY-SCOPED BY CONSTRUCTION and must never be cached or
        reused across entities: a caller that asks about company A must not
        apply that answer to company B. When no entity id is supplied no
        per-entity read is performed, so the `observation` context is not
        advertised at all rather than being claimed owner-wide.
        """
        origin = self._origin
        count = None
        state = 'unconfigured'
        has_subject = False
        # REV5-01: the bounded-identifier rule is enforced at the boundary rather
        # than left as an unused helper. A malformed id must not be passed to the
        # owner as though it were addressable.
        entity_id = safe_entity_id(entity_id)
        # A prefetched mapping verdict joins here; None means "not prefetched",
        # so the serial path still runs the check itself.
        confirmed = None
        if prefetch is not None and 'mapping' in prefetch:
            try:
                confirmed = bool(prefetch['mapping'].result())
            except Exception:
                _LOGGER.debug("Prefetched return mapping failed for %s", entity_id, exc_info=True)
                confirmed = False
        # B03: a company-scoped return that names a DIFFERENT company than the
        # link being composed is cross-scope injection; collapse it to the plain
        # fallback instead of echoing it back to the caller. CROSS-ID-DASHBOARD-
        # RETURN: the one exception is a StockWiki-verified dual-workspace
        # mapping - the Dashboard's business entity/listing resolving to the
        # SAME issuer coordinates and listing credentials as this r25 entity.
        # Only that verified correspondence confirms the original business
        # return address; every other case (wrong listing, unverified identity,
        # unconfigured bridge, unreadable workspace) keeps the fallback while
        # the result, history and observations stay readable.
        if return_to and company_return_entity(return_to) not in (None, entity_id):
            # Verification is only meaningful for the one absolute form a back
            # link can actually navigate: a trusted-loopback company URL.
            # Hash routes naming another company and foreign origins collapse
            # exactly as before, without touching the identity bridge.
            if (entity_id and origin
                    and (confirmed is True or (confirmed is None and safe_absolute_company_return(return_to)
                                               and self._confirm_return_mapping(entity_id, return_to)))):
                pass  # keep the exact return_to; capability() re-validates it.
            else:
                return_to = FALLBACK_RETURN
        if entity_id and origin:
            state = 'unreadable'
            try:
                if prefetch is not None and 'history' in prefetch:
                    history = prefetch['history'].result()
                else:
                    history = self._read_owner_history(entity_id)
            except Exception as exc:
                _LOGGER.debug("Owner history read failed for %s", entity_id, exc_info=True)
                self._record_failure(exc, 'company.history')
                # An unreadable owner is NOT "no observations"; the state stays
                # `unreadable` so the count is never mistaken for a real zero.
                history = None
            if isinstance(history, dict) and history.get('available') is False:
                # The owner explicitly reports that it cannot serve this
                # entity's observations (`owner_observation_database_missing`).
                # That is "cannot read", not "has none".
                history = None
            rows = history.get('observations') if isinstance(history, dict) else None
            if isinstance(rows, list):
                state = 'counted'
                # REV3-03/REV4-01: a `fact` row is stored reference information,
                # not a scored formal result, so it must not enable the
                # observation context. Counting it would publish a capability
                # the UI then refuses -- the exact failure this card prevents.
                formal = [row for row in rows if self._is_formal_scored_observation(row)]
                count = len(formal)
                # REV4-03: `subject` is only addressable when a formal row
                # actually carries an analysis_subject_id (the column exists but
                # is NULL for legacy rows).
                has_subject = any(row.get('analysis_subject_id') for row in formal)
        value = capability(base_origin=origin, observation_count=count,
                           observation_state=state, has_subject=has_subject,
                           return_to=return_to, ui_served=self._ui_served)
        # The frozen `IQSLink` is `additionalProperties: false`; adding any key
        # here would break the Dashboard contract, so the exact deep link is
        # composed by the UI from `routes.results` + the observation id.
        return value

    def read_company_result(self, entity_id, result_id):
        """Read an owner result and distinguish a missing pin from an unavailable store."""
        owner_payload = self._company_results().company_result(entity_id, result_id)
        try:
            response = projection.project_result(owner_payload)
        except projection.ProjectionError as error:
            raise ProductError(error.code, error.message, error.status) from error
        if result_id is not None:
            result = response['company_result']
            if result is None:
                reason = response['reason_code']
                if reason in {'observation_store_missing', 'observation_store_unavailable'}:
                    raise ProductError(reason, '观察库暂时不可用，无法读取固定的公司结果。', 503)
                raise ProductError('company_result_not_found',
                                   '固定的公司结果不存在或不属于该实体。', 404)
            if result['result_id'] != result_id:
                raise ProductError('company_result_pin_mismatch',
                                   '公司结果所有者返回的结果ID与请求固定ID不一致。', 502)
        return response

    def company_assessment_result(self, entity_id, result_id, return_to):
        """Return the owner snapshot with its entity-scoped IQS link."""
        response = self.read_company_result(entity_id, result_id)
        response['iqs_link'] = self.iqs_link(entity_id, return_to)
        if result_id is not None:
            response['iqs_link'] = pin_company_result_route(
                response['iqs_link'], response['company_result'])
        return response

    def company_assessment_history(self, entity_id, limit, offset):
        """B03: GET `company/history` - bounded owner company result history."""
        owner_payload = self._company_results().company_history(entity_id, limit, offset)
        try:
            return projection.project_history(owner_payload, limit=limit, offset=offset)
        except projection.ProjectionError as error:
            raise ProductError(error.code, error.message, error.status) from error
