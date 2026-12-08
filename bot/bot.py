"""YEPHIEL Telegram botu: telefondan onay ve durum.

Komutlar:
  /start  -> sohbet numaranı gösterir (TELEGRAM_OWNER_CHAT_ID için)
  /ozet   -> bekleyen, onaylı, yayındaki içerik ve bu ayki harcama
  /onay   -> onay bekleyen içerikleri butonlarla listeler
  /yeni <konu> -> yeni içerik fikri ekler
Yeni bir içerik onaya düştüğünde bot kendiliğinden haber verir.
Sadece sahibin sohbetinden gelen mesajlara cevap verir.
"""
import os
import time

import httpx

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
OWNER = os.environ.get("TELEGRAM_OWNER_CHAT_ID", "").strip()
API = os.environ.get("YEPHIEL_API", "http://api:8000")
ADMIN = os.environ.get("ADMIN_TOKEN", "")
TG = f"https://api.telegram.org/bot{TOKEN}"
H = {"Authorization": f"Bearer {ADMIN}"}


def tg(method: str, **params):
    r = httpx.post(f"{TG}/{method}", json=params, timeout=40)
    return r.json()


def say(chat, text, buttons=None):
    p = {"chat_id": chat, "text": text, "parse_mode": "HTML"}
    if buttons:
        p["reply_markup"] = {"inline_keyboard": buttons}
    tg("sendMessage", **p)


def esc(s) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def api(method, path, **kw):
    r = httpx.request(method, f"{API}{path}", headers=H, timeout=120, **kw)
    r.raise_for_status()
    return r.json()


def job_text(j) -> str:
    t = f"<b>#{j['id']}</b> · {j['format']} · {', '.join(j['platforms'])}\n<b>{esc(j['topic'])}</b>"
    if j.get("caption"):
        t += f"\n\n{esc(j['caption'])[:900]}"
    if j.get("face_score") is not None:
        t += f"\n\nYüz benzerliği: {j['face_score'] * 100:.0f}%"
    return t


def send_job(chat, j):
    say(chat, job_text(j), [[{"text": "✅ Onayla", "callback_data": f"ok:{j['id']}"},
                             {"text": "❌ Reddet", "callback_data": f"no:{j['id']}"}]])


def handle_message(m):
    chat = str(m["chat"]["id"])
    text = (m.get("text") or "").strip()
    if text.startswith("/start"):
        say(chat, f"Merhaba! Sohbet numaran: <code>{chat}</code>\n"
                  "Bunu sunucudaki .env dosyasında TELEGRAM_OWNER_CHAT_ID olarak yaz.")
        return
    if chat != OWNER:
        return
    if text.startswith("/ozet"):
        s = api("GET", "/api/summary")
        c = s["counts"]
        say(chat, f"Onay bekleyen: {c['awaiting_approval']}\nOnaylı: {c['approved']}\n"
                  f"Yayında: {c['published']}\nBu ay: {s['month_cost_usd']} $ / {s['budget_usd']} $")
    elif text.startswith("/onay"):
        js = api("GET", "/api/jobs", params={"status": "awaiting_approval"})
        if not js:
            say(chat, "Onay bekleyen içerik yok.")
        for j in js:
            send_job(chat, j)
    elif text.startswith("/yeni"):
        topic = text.removeprefix("/yeni").strip()
        if not topic:
            say(chat, "Kullanım: /yeni Karaköy'de sabah kahvesi")
            return
        j = api("POST", "/api/jobs", json={"topic": topic, "actor": "telegram"})
        say(chat, f"Eklendi: #{j['id']} {esc(topic)}")
    else:
        say(chat, "Komutlar: /ozet, /onay, /yeni &lt;konu&gt;")


def handle_callback(q):
    chat = str(q["message"]["chat"]["id"])
    if chat != OWNER:
        return
    kind, _, jid = q["data"].partition(":")
    action = "approve" if kind == "ok" else "reject"
    try:
        api("POST", f"/api/jobs/{jid}/{action}", json={"actor": "telegram"})
        result = "Onaylandı ✅" if kind == "ok" else "Reddedildi ❌"
    except httpx.HTTPStatusError as e:
        result = f"Olmadı: {e.response.text[:200]}"
    tg("answerCallbackQuery", callback_query_id=q["id"], text=result)
    tg("editMessageReplyMarkup", chat_id=chat, message_id=q["message"]["message_id"],
       reply_markup={"inline_keyboard": []})
    say(chat, f"#{jid}: {result}")


def notify_new(seen: set):
    if not OWNER:
        return
    try:
        js = api("GET", "/api/jobs", params={"status": "awaiting_approval"})
    except Exception:
        return
    for j in js:
        if j["id"] not in seen:
            seen.add(j["id"])
            send_job(OWNER, j)


def main():
    if not TOKEN:
        print("TELEGRAM_BOT_TOKEN yok; bot bekliyor.")
        while True:
            time.sleep(3600)
    offset, seen, last_check = 0, set(), 0.0
    tg("setMyCommands", commands=[
        {"command": "ozet", "description": "Durum özeti"},
        {"command": "onay", "description": "Onay bekleyenler"},
        {"command": "yeni", "description": "Yeni içerik fikri"},
    ])
    while True:
        try:
            res = tg("getUpdates", offset=offset, timeout=25)
            for u in res.get("result", []):
                offset = u["update_id"] + 1
                if "message" in u:
                    handle_message(u["message"])
                elif "callback_query" in u:
                    handle_callback(u["callback_query"])
            if time.time() - last_check > 60:
                notify_new(seen)
                last_check = time.time()
        except Exception as e:
            print("hata:", e)
            time.sleep(5)


if __name__ == "__main__":
    main()
