import os
import sqlite3
from fastapi import FastAPI, Form
from fastapi.responses import Response
from twilio.twiml.messaging_response import MessagingResponse
from whoosh.fields import ID, Schema, TEXT
from whoosh.filedb.filestore import RamStorage
from whoosh.qparser import OrGroup, QueryParser

DB_PATH = os.getenv("FAQ_DB_PATH", "faqs.db")
FALLBACK_REPLY = "عذراً، لم أجد جواباً لسؤالك. يرجى التواصل مع الإدارة للمساعدة."

DEFAULT_FAQS = [
    ("أين تقع الجامعة؟", "يقع الحرم الجامعي الرئيسي في وسط المدينة، ويمكن الوصول إليه عبر المواصلات العامة."),
    ("كيف أسجل في المساقات؟", "يتم التسجيل عبر البوابة الإلكترونية للطلبة خلال فترة السحب والإضافة."),
    ("ما هي ساعات العمل الرسمية؟", "الدوام الرسمي من الأحد إلى الخميس من الساعة 8:00 صباحاً حتى 3:00 عصراً."),
    ("كم رسوم الساعة المعتمدة؟", "تختلف الرسوم حسب التخصص والمرحلة الدراسية؛ راجع دائرة الشؤون المالية."),
    ("كيف أتواصل مع القبول والتسجيل؟", "يمكنك مراجعة عمادة القبول والتسجيل أو إرسال بريد إلكتروني لدائرة التسجيل."),
    ("متى تبدأ الامتحانات النهائية؟", "تُعلن مواعيد الامتحانات النهائية في التقويم الأكاديمي قبل بدء الفصل."),
    ("كيف أطلب كشف علامات؟", "يُطلب كشف العلامات من خلال البوابة الإلكترونية ثم يُستلم من شؤون الطلبة."),
    ("هل يوجد سكن جامعي؟", "نعم، يتوفر سكن للطلبة حسب الشواغر ويجب تقديم طلب مسبق."),
    ("كيف أستعيد كلمة مرور البوابة؟", "استخدم خيار نسيت كلمة المرور في صفحة الدخول أو راجع مركز الحاسوب."),
    ("ما شروط التحويل بين التخصصات؟", "يُشترط تحقيق معدل تراكمي محدد وتوفر مقاعد في التخصص المطلوب."),
    ("هل تتوفر منح دراسية؟", "نعم، تُعلن المنح والمساعدات المالية عبر موقع الجامعة في بداية كل عام."),
    ("أين أجد المكتبة الجامعية؟", "تقع المكتبة في المبنى المركزي وتفتح من 8:00 صباحاً حتى 6:00 مساءً."),
]


def init_faq_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS faqs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL
        )
        """
    )
    count = conn.execute("SELECT COUNT(*) FROM faqs").fetchone()[0]
    if count == 0:
        conn.executemany(
            "INSERT INTO faqs (question, answer) VALUES (?, ?)",
            DEFAULT_FAQS,
        )
    conn.commit()
    return conn


def get_faqs(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    return conn.execute("SELECT question, answer FROM faqs").fetchall()


def build_faq_index(rows: list[tuple[str, str]]):
    schema = Schema(
        doc_id=ID(stored=True),
        question=TEXT(stored=True),
        answer=TEXT(stored=True),
    )
    index = RamStorage().create_index(schema)
    writer = index.writer()
    for i, (question, answer) in enumerate(rows):
        writer.add_document(doc_id=str(i), question=question, answer=answer)
    writer.commit()
    parser = QueryParser("question", index.schema, group=OrGroup)
    return index, parser


def find_answer(question: str, index, parser, threshold: float = 1.5) -> str | None:
    cleaned = (question or "").strip()
    if not cleaned:
        return None
    query = parser.parse(cleaned)
    with index.searcher() as searcher:
        results = searcher.search(query, limit=1)
        if not results or results.score(0) < threshold:
            return None
        return results[0]["answer"]


conn = init_faq_db(DB_PATH)
faq_rows = get_faqs(conn)
faq_index, faq_parser = build_faq_index(faq_rows)

app = FastAPI(title="WhatsApp FAQ Bot")


@app.get("/")
def health_check():
    return {"status": "ok", "faqs_count": len(faq_rows)}


@app.post("/whatsapp-webhook")
def whatsapp_webhook(Body: str = Form(...), From: str = Form(...)):
    _ = From  # محفوظ لقراءة رقم المرسل حسب متطلبات Twilio
    answer = find_answer(Body, faq_index, faq_parser) or FALLBACK_REPLY
    twiml = MessagingResponse()
    twiml.message(answer)
    return Response(content=str(twiml), media_type="application/xml")