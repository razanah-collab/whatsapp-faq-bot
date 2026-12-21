import os
import httpx
from fastapi import HTTPException
from fastapi.responses import PlainTextResponse

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "razanah_verify_123")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "1561541170368547")


@app.get("/meta-webhook")
def verify_meta_webhook(request: Request):
    params = request.query_params
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == META_VERIFY_TOKEN:
        return PlainTextResponse(content=params.get("hub.challenge", ""), status_code=200)
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/meta-webhook")
async def meta_webhook(request: Request):
    payload = await request.json()
    try:
        entry = payload["entry"][0]
        change = entry["changes"][0]
        value = change["value"]
        messages = value.get("messages")
        if not messages:
            return {"status": "ignored"}

        msg = messages[0]
        if msg.get("type") != "text":
            return {"status": "unsupported_type"}

        sender = msg["from"]
        user_text = msg["text"]["body"]

        answer = find_answer(user_text, faq_index, faq_parser) or FALLBACK_REPLY

        url = f"https://graph.facebook.com/v25.0/{META_PHONE_NUMBER_ID}/messages"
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
    except Exception as e:
        return {"status": "error", "detail": str(e)}

    return {"status": "ok"}
