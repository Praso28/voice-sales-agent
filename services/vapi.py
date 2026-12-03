"""Outbound calls through the Vapi API."""

import httpx

from config import settings


def is_vapi_configured() -> bool:
    return bool(settings.VAPI_API_KEY and settings.VAPI_ASSISTANT_ID and settings.VAPI_PHONE_NUMBER_ID)


async def place_call(phone_number: str, name: str = "Valued Prospect") -> dict:
    """Starts an outbound call. Raises httpx errors on failure."""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.vapi.ai/call",
            headers={"Authorization": f"Bearer {settings.VAPI_API_KEY}"},
            json={
                "assistantId": settings.VAPI_ASSISTANT_ID,
                "phoneNumberId": settings.VAPI_PHONE_NUMBER_ID,
                "customer": {"number": phone_number, "name": name},
            },
            timeout=15.0,
        )
        response.raise_for_status()
        return response.json()
