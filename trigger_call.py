"""CLI utility to trigger outbound calls for test calls."""

import argparse
import sys
import requests
from config import settings


def trigger_call(phone_number: str, name: str = "Valued Prospect"):
    target_number = phone_number.strip()
    if not target_number.startswith("+"):
        target_number = f"+91{target_number}" if len(target_number) == 10 else f"+{target_number}"

    print("\n" + "=" * 60)
    print(" 📞 OUTBOUND CALL DISPATCHER")
    print("=" * 60)
    print(f" Target Number : {target_number}")
    print(f" Prospect Name : {name}")
    print("=" * 60)

    # Check if local backend is running or dispatch directly via Vapi API
    try:
        # 1. Try via local FastAPI backend
        local_url = f"http://localhost:{settings.PORT}/trigger-call"
        print(f"Attempting dispatch via local backend: {local_url}...")
        headers = {"X-API-Key": settings.API_SECRET_KEY} if settings.API_SECRET_KEY else {}
        res = requests.post(local_url, json={"phone_number": target_number, "customer_name": name}, headers=headers, timeout=20)
        if res.status_code == 200:
            print("\n✅ Call triggered successfully via local backend!")
            print(res.json())
            return
        # The backend answered, so do not dial a second time
        print(f"\n❌ Backend error ({res.status_code}): {res.text}\n")
        return
    except requests.ConnectionError:
        print("ℹ️ Local backend not running. Calling the Vapi API directly...")
    except requests.RequestException as e:
        print(f"\n❌ No clear answer from the backend ({e}). Not retrying, to avoid a double call.\n")
        return

    # 2. Direct Vapi API Fallback
    if not settings.VAPI_API_KEY or not settings.VAPI_ASSISTANT_ID or not settings.VAPI_PHONE_NUMBER_ID:
        print("\n❌ Error: Missing Vapi configuration in .env.")
        print("Ensure VAPI_API_KEY, VAPI_ASSISTANT_ID, and VAPI_PHONE_NUMBER_ID are set.")
        return

    headers = {
        "Authorization": f"Bearer {settings.VAPI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "assistantId": settings.VAPI_ASSISTANT_ID,
        "phoneNumberId": settings.VAPI_PHONE_NUMBER_ID,
        "customer": {
            "number": target_number,
            "name": name,
        },
    }

    try:
        res = requests.post("https://api.vapi.ai/call", json=payload, headers=headers, timeout=15)
        if res.status_code in [200, 201]:
            data = res.json()
            print("\n✅ Call initiated directly via Vapi API!")
            print(f"Call ID: {data.get('id')}")
            print(f"Status : {data.get('status')}\n")
        else:
            print(f"\n❌ Error from Vapi API ({res.status_code}): {res.text}\n")
    except Exception as e:
        print(f"\n❌ Failed to trigger call: {e}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Trigger outbound call from the voice agent")
    parser.add_argument("--to", type=str, default=settings.PILOT_PHONE_NUMBER, help="Phone number to call (default: pilot number from .env)")
    parser.add_argument("--name", type=str, default="Valued Prospect", help="Prospect Name")
    args = parser.parse_args()
    trigger_call(phone_number=args.to, name=args.name)
