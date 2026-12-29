import os
import httpx
from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "razanah_verify_123")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "1561541170368547")
GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v21.0")


@app.get("/meta-webhook")
def verify_meta_webhook(request: Request):
    params = request.query_params
    if (
        params.get("hub.mode") == "subscribe"
        and params.get("hub.verify_token") == META_VERIFY_TOKEN
    ):
        return PlainTextResponse(
            content=params.get("hub.challenge", ""),
            status_code=200,
        )
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/meta-webhook")
async def meta_webhook(request: Request):
    payload = await request.json()
    try:
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for msg in value.get("messages", []):
                    if msg.get("type") != "text":
                        continue

                    sender = msg.get("from")
                    user_text = msg.get("text", {}).get("body", "")
                    if not sender or not user_text:
                        continue

                    answer = (
                        find_answer(user_text, faq_index, faq_parser)
                        or FALLBACK_REPLY
                    )

                    url = (
                        f"https://graph.facebook.com/{GRAPH_API_VERSION}/"
                        f"{META_PHONE_NUMBER_ID}/messages"
                    )
                    headers = {
                        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
                        "Content-Type": "application/json",
                    }
                    body = {
                        "messaging_product": "whatsapp",
                        "to": sender,
                        "type": "text",
                        "text": {"body": answer},
                    }
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        res = await client.post(url, headers=headers, json=body)
                        res.raise_for_status()
    except Exception as exc:
        print(f"META_WEBHOOK_ERROR: {exc}")
        return {"status": "error", "detail": str(exc)}

    return {"status": "ok"}
