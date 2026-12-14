import httpx

from app.config import Settings


class MetaClient:
    base_url = "https://graph.facebook.com"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client

    async def send_reply(self, channel: str, recipient_id: str, text: str) -> None:
        if not self.settings.meta_access_token:
            raise RuntimeError("Meta access token is not configured")
        version = self.settings.meta_graph_version.strip("/")
        if channel == "whatsapp":
            if not self.settings.whatsapp_phone_number_id:
                raise RuntimeError("WhatsApp phone number ID is not configured")
            path = f"/{version}/{self.settings.whatsapp_phone_number_id}/messages"
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_id,
                "type": "text",
                "text": {"body": text},
            }
        elif channel == "instagram":
            path = f"/{version}/me/messages"
            payload = {"recipient": {"id": recipient_id}, "message": {"text": text}}
        else:
            raise ValueError("Unsupported Meta messaging channel")

        headers = {"Authorization": f"Bearer {self.settings.meta_access_token}"}
        if self.client is not None:
            response = await self.client.post(f"{self.base_url}{path}", headers=headers, json=payload)
            response.raise_for_status()
            return
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(f"{self.base_url}{path}", headers=headers, json=payload)
            response.raise_for_status()
