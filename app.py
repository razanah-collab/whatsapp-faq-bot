import os
import sqlite3
import tempfile
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from whoosh import index
from whoosh.fields import ID, TEXT, Schema
from whoosh.qparser import MultifieldParser

app = FastAPI(title="University WhatsApp FAQ Bot")

DB_PATH = Path(tempfile.gettempdir()) / "faq.db"
INDEX_DIR = Path(tempfile.gettempdir()) / "whoosh_index"
FALLBACK_REPLY = (
    "عذراً، لم أجد إجابة دقيقة لسؤالك. جرّبي السؤال عن المنح، التسجيل، أو الرسوم."
)

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "razanah_verify_123")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "")
GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v21.0").strip() or "v21.0"

print(
    f"ENV CHECK: verify={bool(META_VERIFY_TOKEN)} "
    f"token={bool(WHATSAPP_TOKEN)} phone_id={bool(META_PHONE_NUMBER_ID)} "
    f"graph={GRAPH_API_VERSION}"
)
if not WHATSAPP_TOKEN or not META_PHONE_NUMBER_ID:
    print("WARNING: Missing WHATSAPP_TOKEN or META_PHONE_NUMBER_ID")

DEFAULT_FAQS = [
    (
        "هل يوجد منح؟",
        "نعم، تتوفر منح تفوق دراسي ومنح اجتماعية حسب المعدل والظروف، ويمكن مراجعة عمادة شؤون الطلبة.",
    ),
    (
        "كيف أسجل المواد؟",
        "يتم تسجيل المواد إلكترونياً عبر البوابة الأكاديمية خلال فترة السحب والإضافة.",
    ),
    (
        "ما هي مواعيد الدوام؟",
        "الدوام الرسمي من الأحد إلى الخميس من الساعة 8:00 صباحاً حتى 3:00 مساءً.",
    ),
]


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE IF NOT EXISTS faqs (id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT, answer TEXT)"
    )
    count = cur.execute("SELECT COUNT(*) FROM faqs").fetchone()[0]
    if count == 0:
        cur.executemany(
            "INSERT INTO faqs (question, answer) VALUES (?, ?)", DEFAULT_FAQS
        )
        conn.commit()
    rows = cur.execute("SELECT id, question, answer FROM faqs").fetchall()
    conn.close()
    return rows


def build_whoosh_index(rows):
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    schema = Schema(
        id=ID(stored=True), question=TEXT(stored=True), answer=TEXT(stored=True)
    )
    ix = index.create_in(str(INDEX_DIR), schema)
    writer = ix.writer()
    for row_id, question, answer in rows:
        writer.add_document(id=str(row_id), question=question, answer=answer)
    writer.commit()
    parser = MultifieldParser(["question", "answer"], schema=schema)
    return ix, parser


faq_rows = init_db()
faq_index, faq_parser = build_whoosh_index(faq_rows)
print(f"DB READY: {len(faq_rows)} faqs, index at {INDEX_DIR}")


def find_answer(query: str, ix, parser):
    text = (query or "").strip()
    if not text:
        return None
    if "منح" in text or "منحة" in text or "scholarship" in text.lower():
        for _, q, a in faq_rows:
            if "منح" in q or "منحة" in q:
                return a
    with ix.searcher() as searcher:
        q = parser.parse(text)
        results = searcher.search(q, limit=1)
        if results:
            return results[0]["answer"]
    return None


@app.get("/")
def health_check():
    return {"status": "ok", "faqs_count": len(faq_rows)}


@app.get("/debug")
def debug():
    return {
        "db_count": len(faq_rows),
        "whoosh_exists": INDEX_DIR.exists(),
        "env": {
            "verify": bool(META_VERIFY_TOKEN),
            "token": bool(WHATSAPP_TOKEN),
            "phone_id": META_PHONE_NUMBER_ID,
            "graph": GRAPH_API_VERSION,
        },
    }


@app.post("/whatsapp-webhook")
def whatsapp_webhook(Body: str = Form(...), From: str = Form(...)):
    _ = From
    answer = find_answer(Body, faq_index, faq_parser) or FALLBACK_REPLY
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Message>{answer}</Message></Response>"
    )
    return Response(content=xml, media_type="application/xml")


@app.get("/meta-webhook")
def verify_meta_webhook(request: Request):
    params = request.query_params
    if (
        params.get("hub.mode") == "subscribe"
        and params.get("hub.verify_token") == META_VERIFY_TOKEN
    ):
        return PlainTextResponse(
            content=params.get("hub.challenge", ""), status_code=200
        )
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/meta-webhook")
async def meta_webhook(request: Request):
    print("META_WEBHOOK_RECEIVED")
    try:
        payload = await request.json()
    except Exception as exc:
        print(f"META_WEBHOOK_ERROR: invalid json {exc}")
        return {"status": "ignored"}

    print(f"META_WEBHOOK_PAYLOAD: {payload}")

    try:
        entry = payload["entry"][0]
        change = entry["changes"][0]
        value = change["value"]
        messages = value.get("messages")
        if not messages:
            print("META_WEBHOOK: no messages (status event)")
            return {"status": "ignored"}

        msg = messages[0]
        if msg.get("type") != "text":
            print(f"META_WEBHOOK: unsupported type {msg.get('type')}")
            return {"status": "unsupported_type"}

        sender = msg["from"]
        user_text = msg["text"]["body"]
        print(f"META_WEBHOOK: from={sender} text={user_text!r}")

        answer = find_answer(user_text, faq_index, faq_parser) or FALLBACK_REPLY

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
            print(f"META_WEBHOOK_SENT: {res.status_code} {res.text}")
            if res.status_code >= 400:
                return {"status": "error", "detail": res.text}
    except Exception as exc:
        print(f"META_WEBHOOK_ERROR: {exc}")
        return {"status": "error", "detail": str(exc)}

    return {"status": "ok"}
