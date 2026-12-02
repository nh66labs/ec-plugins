"""Talking to the HRMS: its MCP endpoint, and its person lookup.

The HRMS decides everything — who the person is, what they may see. This module
only carries a call there and brings the answer back, with the signed identity
Enterprise Claw sent passed through **unchanged**: the HRMS verifies it, so this
server needs no key to check it and could not forge one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from hrms_mcp.config import Settings

#: What a person is told, with no assistant to word it, when nothing was done.
_TRY_LATER = "The HR system could not be reached, so nothing was changed. Please try again shortly."
_TELL_ADMIN = (
    "The HR system did not accept the request, so nothing was changed. "
    "Please tell your HR system administrator."
)


class HrmsError(Exception):
    """Why the HRMS gave no answer, in a sentence the assistant can relay.

    ``outcome_unknown`` is set when the request may have reached the HRMS and been
    acted on, so a write must not be reported as not done. ``person`` is the sentence
    for when it is shown to the person as it is, with no assistant to word it.
    """

    def __init__(self, message: str, *, outcome_unknown: bool = False, person: str = "") -> None:
        super().__init__(message)
        self.outcome_unknown = outcome_unknown
        self.person = person or message


def _garbled() -> HrmsError:
    """An answer that cannot be read: the request may still have been acted on."""
    return HrmsError("The HRMS did not answer with MCP JSON.", outcome_unknown=True)


@dataclass
class Hrms:
    settings: Settings
    #: Test seam: a fake HRMS answers through an ``httpx.MockTransport``.
    transport: httpx.AsyncBaseTransport | None = None

    def _client(self) -> httpx.AsyncClient:
        # Redirects are refused: following one would hand the API key or the
        # lookup token to whatever host the redirect names.
        return httpx.AsyncClient(
            transport=self.transport,
            timeout=self.settings.hrms_timeout_seconds,
            follow_redirects=False,
        )

    async def call(self, tool: str, arguments: dict[str, Any], identity: dict[str, Any]) -> Any:
        """Run one of the HRMS's tools as the person the identity names.

        Returns its result parsed as JSON where it is JSON, else as text.
        """
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments, "_identity": identity},
        }
        try:
            async with self._client() as http:
                response = await http.post(
                    self.settings.hrms_mcp_url,
                    json=payload,
                    headers={
                        "X-API-Key": self.settings.hrms_api_key,
                        "Accept": "application/json",
                    },
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            # Never sent, so certainly not acted on.
            raise HrmsError("The HRMS could not be reached.", person=_TRY_LATER) from None
        except httpx.TimeoutException:
            raise HrmsError(
                "The HRMS did not answer in time. Try again shortly.", outcome_unknown=True
            ) from None
        except httpx.HTTPError:
            raise HrmsError("The HRMS could not be reached.", outcome_unknown=True) from None

        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise HrmsError("The HRMS refused this server's API key.", person=_TELL_ADMIN)
        if response.is_redirect or response.status_code >= httpx.codes.BAD_REQUEST:
            raise HrmsError(
                f"The HRMS answered {response.status_code}.",
                person=_TELL_ADMIN,
                outcome_unknown=response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR,
            )
        try:
            envelope = response.json()
        except ValueError:
            raise _garbled() from None
        if not isinstance(envelope, dict):
            raise _garbled()

        error = envelope.get("error")
        if error:
            if not isinstance(error, dict):
                raise _garbled()
            if error.get("code") == -32001:
                raise HrmsError(
                    "The HRMS did not accept who is asking. Tell the person this could "
                    "not be checked for them right now.",
                    person=(
                        "The HR system could not check who you are, so nothing was changed. "
                        "Please try again shortly."
                    ),
                )
            raise HrmsError(
                f"The HRMS refused the request: {error.get('message', 'unknown')}",
                person=_TELL_ADMIN,
                # -32603, an internal error, can come after the work was done.
                outcome_unknown=error.get("code") == -32603,
            )

        result = envelope.get("result") or {}
        if not isinstance(result, dict) or not isinstance(result.get("content", []), list):
            raise _garbled()
        parts = [p.get("text", "") for p in result.get("content", []) if isinstance(p, dict)]
        if not all(isinstance(p, str) for p in parts):
            raise _garbled()
        text = "".join(parts)
        if result.get("isError"):
            if not text:
                raise HrmsError("The HRMS reported an error.", person=_TELL_ADMIN)
            raise HrmsError(text)
        try:
            return json.loads(text)
        except ValueError:
            return text

    async def lookup(self, email: str) -> tuple[int, dict[str, Any] | None]:
        """Find a person by work email: the status, and only the two fields
        Enterprise Claw needs — never the rest of their record."""
        try:
            async with self._client() as http:
                response = await http.get(
                    self.settings.hrms_lookup_url,
                    params={"value": email},
                    headers={"Authorization": f"Bearer {self.settings.hrms_lookup_token}"},
                )
        except httpx.HTTPError:
            return 502, None
        if response.status_code != httpx.codes.OK:
            status = response.status_code if response.status_code == 404 else 502
            return status, None
        try:
            body = response.json()
        except ValueError:
            return 502, None
        user_id = body.get("saas_user_id") if isinstance(body, dict) else None
        if not isinstance(user_id, str) or not user_id:
            return 502, None
        return 200, {"saas_user_id": user_id, "persona_id": body.get("persona_id") or "employee"}
