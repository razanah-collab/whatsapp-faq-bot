import os
import requests
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse

app = FastAPI()

VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "razanah_verify_123")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "1561541170368547")
FALLBACK = "عذراً، لم أجد إجابة مناسبة لسؤالك."


@app.get("/")
def health():
    return {"status": "ok"}


@app.get("/meta-webhook")
def verify_meta_webhook(
    hub_mode: str = "",
    hub_verify_token: str = "",
    hub_challenge: str = "",
):
    if hub_mode == "subscribe" and hub_verify_token == VERIFY_TOKEN:
        return PlainTextResponse(content=hub_challenge, status_code=200)
    return PlainTextResponse(content="Forbidden", status_code=403)


def send_whatsapp_reply(to_number: str, text: str) -> None:
    if not WHATSAPP_TOKEN or not PHONE_NUMBER_ID:
        print("Missing WHATSAPP_TOKEN or META_PHONE_NUMBER_ID")
        return

    url = f"https://graph.facebook.com/v25.0/{PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": text},
    }
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=15)
        print("Meta send status:", res.status_code, res.text)
    except Exception as exc:
        print("Meta send error:", exc)


@app.post("/meta-webhook")
async def meta_webhook(request: Request):
    data = await request.json()
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                if msg.get("type") == "text":
                    sender = msg.get("from")
                    body = msg.get("text", {}).get("body", "")
                    # اربطيها بدالة البحث في SQLite/Whoosh الموجودة في مشروعك:
                    answer = find_answer(body, faq_index, faq_parser) or FALLBACK
                    if sender:
                        send_whatsapp_reply(sender, answer)
    return {"status": "received"}
