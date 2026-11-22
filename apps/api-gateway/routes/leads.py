"""The lead intake webhook: a business's website, ad form or CRM posts each new lead here.

    POST /v1/leads
    Authorization: Bearer arohha_live_...
    {"phone": "+919876543210", "name": "Lakshmi", "source": "website", "note": "asked about pricing"}

The answer is 202: the lead is queued, and the agent rings it as soon as it is due, between 09:00
and 21:00 India time. Sending the same number again queues it again.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Request, status
from lead_store import LEADS_SCOPE, LeadRejectedError, LeadsNotEnabledError, LeadStore

router = APIRouter(prefix="/v1", tags=["leads"])

CALLING_HOURS_NOTE = "Leads are called between 09:00 and 21:00 India time."


@router.post("/leads", status_code=status.HTTP_202_ACCEPTED)
async def add_lead(request: Request, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    store: LeadStore = request.app.state.lead_store
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    owner = await store.key_owner(key.strip()) if scheme.lower() == "bearer" else None
    if owner is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown API key", {"WWW-Authenticate": "Bearer"})
    if LEADS_SCOPE not in owner.scopes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this API key may not send leads")
    try:
        lead = await store.add_lead(owner.tenant_id, body)
    except LeadRejectedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except LeadsNotEnabledError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    return {**lead, "calling_hours": CALLING_HOURS_NOTE}
