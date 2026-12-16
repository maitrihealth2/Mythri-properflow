import os
import pathlib
import httpx
from fastapi import HTTPException
from dotenv import load_dotenv

_BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv(_BACKEND_DIR / ".env.local", override=True)

FIREBASE_API_KEY = os.getenv("FIREBASE_API_KEY")

_FIREBASE_ERROR_MAP = {
    "INVALID_LOGIN_CREDENTIALS": "Invalid email or password.",
    "INVALID_PASSWORD": "Invalid email or password.",
    "EMAIL_NOT_FOUND": "Invalid email or password.",
    "EMAIL_EXISTS": "An account with this email already exists.",
    "WEAK_PASSWORD": "Password should be at least 6 characters.",
    "TOO_MANY_ATTEMPTS_TRY_LATER": "Too many attempts. Please try again later.",
    "USER_DISABLED": "This account has been disabled.",
}


class FirebaseClient:
    def __init__(self, api_key: str = FIREBASE_API_KEY):
        self.api_key = api_key
        self.base_url = "https://identitytoolkit.googleapis.com/v1/accounts"

    async def _post_firebase(
        self,
        action: str,
        payload: dict,
        default_error: str,
        error_status: int,
    ) -> dict:
        """Send a Firebase Identity Toolkit POST request with safe timeout and error mapping."""
        if not self.api_key:
            raise HTTPException(
                status_code=503,
                detail="Authentication service is not configured.",
            )
        url = f"{self.base_url}:{action}?key={self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(url, json=payload)
        except httpx.RequestError:
            raise HTTPException(
                status_code=503,
                detail="Authentication service temporarily unavailable. Please try again.",
            )

        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {}

        if not response.is_success:
            raw_msg = data.get("error", {}).get("message", "")
            friendly_msg = _FIREBASE_ERROR_MAP.get(raw_msg.split(" : ")[0].strip(), default_error)
            raise HTTPException(status_code=error_status, detail=friendly_msg)

        return data

    async def register(self, email: str, password: str):
        return await self._post_firebase(
            "signUp",
            {"email": email, "password": password, "returnSecureToken": True},
            "Registration failed.",
            400,
        )

    async def login(self, email: str, password: str):
        return await self._post_firebase(
            "signInWithPassword",
            {"email": email, "password": password, "returnSecureToken": True},
            "Invalid email or password.",
            401,
        )

    async def send_password_reset(self, email: str):
        return await self._post_firebase(
            "sendOobCode",
            {"requestType": "PASSWORD_RESET", "email": email},
            "Failed to send reset email.",
            400,
        )

firebase_client = FirebaseClient()
