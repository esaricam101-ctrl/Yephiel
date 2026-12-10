"""YEPHIEL Telegram botu: telefondan onay ve durum.

Komutlar:
  /start  -> sohbet numaranı gösterir (TELEGRAM_OWNER_CHAT_ID için)
  /ozet   -> bekleyen, onaylı, yayındaki içerik ve bu ayki harcama
  /onay   -> onay bekleyen içerikleri butonlarla listeler
  /yeni <konu> -> yeni içerik fikri ekler
Faz 2 (görsel ve yüz):
  /gorsel <no> -> o içerik için görsel üretir (yüz kontrolünden geçeni gönderir)
  /yuz         -> yüz seti, LoRA, eşik ve harcama durumu
  /aday [sayı] -> referans setini büyütmek için aday görseller üretir (ücretsiz GPU)
  /lora        -> LoRA durumunu gösterir; /lora egit eğitimi sıraya koyar
Görsel işleri Kaggle'ın ücretsiz GPU'sunda sırayla çalışır (iş başına ~15-30 dk). Para harcanmaz.
  /test        -> Faz 2 kapanış testi: 20 görsel üretir, hepsi onayına gelir
  /esik        -> senin "bu o / değil" seçimlerine göre yüz eşiğini ayarlar
  Bota bir fotoğraf gönderirsen yüz benzerliğini ölçer (ücretsiz).
Faz 3 (ses, video, içerik motoru):
  /ses            -> Yephiel'in sesi; /ses aday [tarif] -> aday sesler üretir, birini seçersin
  /video <konu>   -> 60 sn'lik dikey video (Shorts/Reels) hazırlar; /video 12 -> 12 numaralı içerik için
  /video durum    -> hazırlanan videoların aşaması
  /hafta          -> önümüzdeki 7 günün içerik planını yazar
  /metin          -> metin modeli kör testi (/metin test başlatır, A/B/C... oylarsın)
Yeni bir içerik onaya düştüğünde, aday görsel geldiğinde veya bir hata olduğunda
bot kendiliğinden haber verir.
Sadece sahibin sohbetinden gelen mesajlara cevap verir.
"""
import json
import os
import time

import httpx

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
OWNER = os.environ.get("TELEGRAM_OWNER_CHAT_ID", "").strip()
API = os.environ.get("YEPHIEL_API", "http://api:8000")
ADMIN = os.environ.get("ADMIN_TOKEN", "")
TG = f"https://api.telegram.org/bot{TOKEN}"
H = {"Authorization": f"Bearer {ADMIN}"}
SEEN: set = set()  # onaya gönderilmiş içerikler; yeniden üretilen içerik tekrar gönderilsin diye çıkarılır


def tg(method: str, **params):
    r = httpx.post(f"{TG}/{method}", json=params, timeout=40)
    return r.json()


def say(chat, text, buttons=None):
    p = {"chat_id": chat, "text": text, "parse_mode": "HTML"}
    if buttons:
        p["reply_markup"] = {"inline_keyboard": buttons}
    tg("sendMessage", **p)


def photo(chat, data: bytes, caption: str, buttons=None):
    p = {"chat_id": chat, "caption": caption[:1024], "parse_mode": "HTML"}
    if buttons:
        p["reply_markup"] = json.dumps({"inline_keyboard": buttons})
    httpx.post(f"{TG}/sendPhoto", data=p, files={"photo": ("gorsel.jpg", data, "image/jpeg")}, timeout=60)


def video(chat, data: bytes, caption: str, buttons=None):
    p = {"chat_id": chat, "caption": caption[:1024], "parse_mode": "HTML", "supports_streaming": "true"}
    if buttons:
        p["reply_markup"] = json.dumps({"inline_keyboard": buttons})
    r = httpx.post(f"{TG}/sendVideo", data=p, files={"video": ("yephiel.mp4", data, "video/mp4")}, timeout=300)
    r.raise_for_status()


def audio(chat, data: bytes, caption: str, buttons=None):
    p = {"chat_id": chat, "caption": caption[:1024], "parse_mode": "HTML", "title": "Yephiel ses adayı"}
    if buttons:
        p["reply_markup"] = json.dumps({"inline_keyboard": buttons})
    r = httpx.post(f"{TG}/sendAudio", data=p, files={"audio": ("ses.wav", data, "audio/wav")}, timeout=120)
    r.raise_for_status()


def media(url: str) -> bytes:
    r = httpx.get(f"{API}{url}", timeout=60)
    r.raise_for_status()
    return r.content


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
    buttons = [[{"text": "✅ Onayla", "callback_data": f"ok:{j['id']}"},
                {"text": "❌ Reddet", "callback_data": f"no:{j['id']}"}]]
    if j.get("video_url"):
        buttons.append([{"text": "🔄 Videoyu yeniden yap", "callback_data": f"vid:{j['id']}"}])
        try:
            video(chat, media(j["video_url"]), job_text(j), buttons)
            return
        except httpx.HTTPError:
            pass
    if j.get("image_url"):
        buttons.append([{"text": "🔄 Yeni görsel üret", "callback_data": f"img:{j['id']}"}])
        try:
            photo(chat, media(j["image_url"]), job_text(j), buttons)
            return
        except httpx.HTTPError:
            pass
    say(chat, job_text(j), buttons)


def send_candidate(chat, a):
    score = a.get("face_score")
    cap = (f"Referans adayı #{a['id']} · yüz benzerliği {score * 100:.0f}%\n"
           "Bu Yephiel mi? Sadece emin olduklarına ✅ de; eğitim seti bunlardan oluşur.")
    buttons = [[{"text": "✅ Bu o", "callback_data": f"rok:{a['id']}"},
                {"text": "❌ Değil", "callback_data": f"rno:{a['id']}"}]]
    try:
        photo(chat, media(a["url"]), cap, buttons)
    except httpx.HTTPError as e:
        say(chat, f"Aday #{a['id']} gönderilemedi: {esc(e)}")


MODE_TR = {"candidates": "aday üretimi", "train": "LoRA eğitimi", "generate": "görsel üretimi"}


def visual_status_text(s) -> str:
    lora = s.get("lora")
    run = s.get("gpu_run")
    req = s.get("gpu_requests") or {}
    c = s.get("candidates", {})
    waiting = []
    if req.get("train"):
        waiting.append("LoRA eğitimi")
    if req.get("candidates"):
        waiting.append(f"{req['candidates']} aday")
    if s.get("images_queued"):
        waiting.append("içerik görselleri")
    lines = [
        "<b>Yüz ve görsel durumu</b> (hepsi ücretsiz)",
        f"Ücretsiz GPU (Kaggle): {'bağlı' if s['gpu_configured'] else 'Kaggle anahtarı girilmemiş'}",
        f"Yüz kontrol modeli: {'hazır' if s['face_model'] else 'kurulu değil'}",
        f"Eğitim seti: {s['training_set']} görsel (en az {s['training_min']}, hedef {s['training_target']})",
        f"Onay bekleyen aday: {c.get('candidate', 0)} · seçtiğin: {c.get('approved', 0)} · "
        f"reddettiğin: {c.get('rejected', 0)}",
        f"Yüz eşiği: {s['threshold'] * 100:.0f}%",
        "LoRA: " + (f"hazır ({lora.get('images')} görselle eğitildi)" if lora else "henüz eğitilmedi"),
        "GPU'da şu an: " + (MODE_TR.get(run["mode"], run["mode"]) if run else "boş"),
        "Sırada: " + (", ".join(waiting) if waiting else "yok"),
    ]
    return "\n".join(lines)


def face_check_photo(chat, m):
    file_id = m["photo"][-1]["file_id"]
    info = tg("getFile", file_id=file_id)["result"]
    data = httpx.get(f"https://api.telegram.org/file/bot{TOKEN}/{info['file_path']}", timeout=60).content
    r = httpx.post(f"{API}/api/face/score", headers=H, content=data, timeout=60)
    if r.status_code != 200:
        say(chat, f"Ölçülemedi: {esc(r.text[:200])}")
        return
    s = r.json()
    if s["score"] is None:
        say(chat, "Bu fotoğrafta yüz bulamadım.")
    else:
        say(chat, f"Yüz benzerliği: <b>{s['score'] * 100:.0f}%</b> (eşik {s['threshold'] * 100:.0f}%) → "
                  + ("Yephiel ✅" if s["passes"] else "Yephiel değil ❌"))


def handle_message(m):
    chat = str(m["chat"]["id"])
    text = (m.get("text") or "").strip()
    if text.startswith("/start"):
        say(chat, f"Merhaba! Sohbet numaran: <code>{chat}</code>\n"
                  "Bunu sunucudaki .env dosyasında TELEGRAM_OWNER_CHAT_ID olarak yaz.")
        return
    if chat != OWNER:
        return
    if m.get("photo"):
        face_check_photo(chat, m)
        return
    if handle_visual(chat, text) or handle_video(chat, text):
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
        say(chat, "Komutlar: /ozet, /onay, /yeni &lt;konu&gt;\nGörsel ve yüz: /yuz, /aday, /lora, "
                  "/gorsel &lt;no&gt;, /test, /esik\nSes ve video: /ses, /video &lt;konu&gt;, /hafta, /metin\n"
                  "Fotoğraf gönderirsen yüz benzerliğini ölçerim.")


def api_try(chat, method, path, **kw):
    """API çağrısı; hata olursa sana sade bir mesajla söyler ve None döner."""
    try:
        return api(method, path, **kw)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", e.response.text)
        except ValueError:
            detail = e.response.text
        say(chat, f"Olmadı: {esc(str(detail)[:300])}")
    except httpx.HTTPError as e:
        say(chat, f"Sunucuya ulaşılamadı: {esc(e)}")
    return None


def make_image(chat, jid):
    SEEN.discard(int(jid))
    r = api_try(chat, "POST", f"/api/jobs/{jid}/image", json={"actor": "telegram"})
    if r:
        say(chat, f"#{jid} görsel sırasına girdi. Ücretsiz GPU'da yaklaşık 15-30 dk sürer; yüz kontrolünden "
                  "geçen görsel buraya gelecek.")


def handle_visual(chat, text) -> bool:
    cmd, _, arg = text.partition(" ")
    arg = arg.strip()
    if cmd == "/yuz":
        s = api_try(chat, "GET", "/api/visual/status")
        if s:
            say(chat, visual_status_text(s))
    elif cmd == "/aday":
        n = min(int(arg), 40) if arg.isdigit() else 20
        r = api_try(chat, "POST", "/api/references/candidates", json={"count": n, "actor": "telegram"})
        if r:
            say(chat, f"{n} aday sıraya girdi (ücretsiz GPU, ~20-40 dk). Yüz kontrolünden geçenler buraya "
                      "gelecek; sadece \"bu o\" dediklerin sete girer.")
    elif cmd == "/lora":
        s = api_try(chat, "GET", "/api/visual/status")
        if not s:
            return True
        run = s.get("gpu_run") or {}
        if run.get("mode") == "train":
            say(chat, "LoRA eğitimi sürüyor (ücretsiz GPU'da birkaç saat). Bitince haber vereceğim.")
        elif arg in ("egit", "eğit", "zorla"):
            r = api_try(chat, "POST", "/api/lora/train", json={"force": arg == "zorla", "actor": "telegram"})
            if r:
                say(chat, f"LoRA eğitimi sıraya girdi: {r['images']} görsel, {r['steps']} adım. Ücretsiz GPU'da "
                          "birkaç saat sürer; bitince haber vereceğim.")
        else:
            say(chat, visual_status_text(s) + "\n\nEğitimi başlatmak için: /lora egit")
    elif cmd == "/gorsel":
        if not arg.lstrip("#").isdigit():
            say(chat, "Kullanım: /gorsel 12  (içerik numarası)")
        else:
            make_image(chat, arg.lstrip("#"))
    elif cmd == "/test":
        r = api_try(chat, "POST", "/api/test-batch", json={"count": 20})
        if r:
            say(chat, "20 test görseli sıraya girdi (ücretsiz GPU, ~30-60 dk). Geldikçe onayla/reddet; "
                      "yüzü tutarlı bulursan Faz 2 tamamdır.")
    elif cmd == "/esik":
        r = api_try(chat, "POST", "/api/face/calibrate", params={"apply": "true"})
        if r and r.get("applied"):
            say(chat, f"Yüz eşiği {r['current'] * 100:.0f}% → <b>{r['threshold'] * 100:.0f}%</b> "
                      f"({r['yes']} 'bu o', {r['no']} 'değil' seçimine göre).")
        elif r:
            say(chat, f"Henüz yeterli seçim yok ({r['yes']} 'bu o', {r['no']} 'değil'; en az 5 ve 3 gerekli).")
    else:
        return False
    return True


# ---------- Faz 3: ses, video, içerik motoru ----------
STAGE_TR = {"assets": "sahne görselleri + ses sırada", "assets_running": "sahne görselleri + ses üretiliyor",
            "clips": "hareketli klipler yapılıyor", "animate": "yedek klipler sırada",
            "animate_running": "yedek klipler üretiliyor", "montage": "montaj", "done": "hazır",
            "failed": "olmadı"}


def make_video(chat, jid):
    SEEN.discard(int(jid))
    say(chat, f"#{jid} için senaryo yazılıyor…")
    r = api_try(chat, "POST", f"/api/jobs/{jid}/short", json={"actor": "telegram"})
    if r:
        say(chat, f"🎬 <b>{esc(r['title'])}</b> (#{jid}): {r['scenes']} sahne. Sahne görselleri ve ses ücretsiz "
                  "GPU'da, klipler ve montaj sunucuda hazırlanır; toplam ~1-3 saat. Hazır olunca video buraya gelir.")


def send_voice_candidate(chat, a):
    cap = (f"Ses adayı #{a['id']}\n<i>{esc(a.get('description'))}</i>\n"
           "Yephiel'in sesi bu olsun mu? Seçtiğin ses bundan sonra her videoda kullanılır.")
    buttons = [[{"text": "✅ Yephiel'in sesi bu", "callback_data": f"vok:{a['id']}"},
                {"text": "❌ Değil", "callback_data": f"vno:{a['id']}"}]]
    try:
        audio(chat, media(a["url"]), cap, buttons)
    except httpx.HTTPError as e:
        say(chat, f"Ses adayı #{a['id']} gönderilemedi: {esc(e)}")


def send_text_task(chat, test_id, t, total):
    room = max(300, 3300 // max(1, len(t["outputs"])))
    body = "\n\n".join(f"<b>{o['letter']}</b>\n{esc(o['text'][:room])}" for o in t["outputs"])
    msg = f"<b>Kör test {t['index'] + 1}/{total}</b>\n<i>{esc(t['prompt'])}</i>\n\n{body}\n\nEn beğendiğin hangisi?"
    buttons = [[{"text": o["letter"], "callback_data": f"tv:{test_id}:{t['index']}:{o['letter']}"}
                for o in t["outputs"]]]
    say(chat, msg[:4096], buttons)


def send_text_test(chat):
    t = api_try(chat, "GET", "/api/text-test")
    if not t:
        return
    if t["status"] == "none":
        say(chat, "Henüz kör test yok. Başlatmak için: /metin test")
    elif t["status"] == "generating":
        say(chat, f"Metinler yazılıyor ({t['ready']}/{len(t['tasks'])}). Bitince haber vereceğim.")
    elif t["status"] == "done":
        r = t["result"]
        lines = [f"{c}: {n} oy" for c, n in sorted(r["tally"].items(), key=lambda x: -x[1])]
        say(chat, "<b>Kör test sonucu</b>\n" + "\n".join(esc(x) for x in lines)
            + f"\n\nAna model: <b>{esc(r['order'][0])}</b>. Yeni test için: /metin test")
    else:
        todo = [x for x in t["tasks"] if not x["vote"]]
        for x in todo:
            send_text_task(chat, t["id"], x, len(t["tasks"]))
        if not todo:
            say(chat, "Hepsini oyladın.")


def handle_video(chat, text) -> bool:
    cmd, _, arg = text.partition(" ")
    arg = arg.strip()
    if cmd == "/ses":
        if arg.startswith("aday"):
            desc = arg.removeprefix("aday").strip()
            r = api_try(chat, "POST", "/api/voice/candidates",
                        json={"count": 4 if desc else 8, "description": desc, "actor": "telegram"})
            if r:
                say(chat, f"{r['count']} aday ses sıraya girdi (ücretsiz GPU, ~20-40 dk). Gelince dinle ve birini "
                          "seç. İstersen tarif de verebilirsin (İngilizce daha iyi): /ses aday soft warm voice")
            return True
        s = api_try(chat, "GET", "/api/voice/status")
        if s:
            v = s.get("voice")
            say(chat, "<b>Yephiel'in sesi</b> (VoxCPM2, ücretsiz)\n"
                      + (f"Seçildi: aday #{v['asset_id']} ({esc(v.get('description'))})" if v else "Henüz seçilmedi.")
                      + f"\nAdaylar: {s['candidates']}\nYeni adaylar için: /ses aday")
    elif cmd == "/video":
        if arg in ("durum", ""):
            s = api_try(chat, "GET", "/api/shorts/status")
            if s:
                rows = [f"#{p['job_id']} {esc(p['title'][:40])}: {STAGE_TR.get(p['stage'], p['stage'])}"
                        + (f" ({esc(p['error'][:80])})" if p.get("error") else "") for p in s["plans"]]
                hf = "bağlı" if s["hf_video"] else "HF_TOKEN yok (klipler yavaş yoldan)"
                say(chat, "<b>Videolar</b>\n" + ("\n".join(rows) or "Henüz video yok.")
                    + f"\n\nHızlı klip (Hugging Face): {hf}\nKullanım: /video &lt;konu&gt; veya /video &lt;no&gt;")
        elif arg.lstrip("#").isdigit():
            make_video(chat, arg.lstrip("#"))
        else:
            j = api_try(chat, "POST", "/api/jobs", json={"topic": arg, "format": "short",
                                                         "platforms": ["instagram", "facebook", "youtube", "tiktok"],
                                                         "actor": "telegram"})
            if j:
                make_video(chat, j["id"])
    elif cmd == "/hafta":
        say(chat, "Haftalık plan yazılıyor…")
        r = api_try(chat, "POST", "/api/plan/week", json={"actor": "telegram"})
        if r:
            icon = {"short": "🎬", "photo": "🖼", "carousel": "🗂", "story": "⏱"}
            rows = [f"{x['scheduled_at'][5:10]} {icon.get(x['format'], '')} #{x['id']} {esc(x['topic'])}" for x in r]
            say(chat, "<b>Önümüzdeki 7 gün</b>\n" + "\n".join(rows)
                + "\n\nHer sabah sırası gelen içerik otomatik hazırlanıp onayına gelir.")
    elif cmd == "/metin":
        if arg == "test":
            r = api_try(chat, "POST", "/api/text-test", json={"actor": "telegram"})
            if r:
                say(chat, f"Kör test başladı: {r['candidates']} ücretsiz model × {r['tasks']} görev. Metinler "
                          "yazılınca buraya gelecek; her görevde en beğendiğini seç (hangi model olduğu gizli).")
        else:
            send_text_test(chat)
    else:
        return False
    return True


def handle_callback(q):
    chat = str(q["message"]["chat"]["id"])
    if chat != OWNER:
        return
    if q["data"].startswith("tv:"):
        _, test_id, idx, letter = q["data"].split(":")
        try:
            r = api("POST", "/api/text-test/vote", json={"test_id": test_id, "index": int(idx), "letter": letter,
                                                         "actor": "telegram"})
            result = f"{letter} seçildi"
        except httpx.HTTPStatusError as e:
            r, result = None, f"Olmadı: {e.response.text[:150]}"
        tg("answerCallbackQuery", callback_query_id=q["id"], text=result)
        tg("editMessageReplyMarkup", chat_id=chat, message_id=q["message"]["message_id"],
           reply_markup={"inline_keyboard": []})
        if r and r["status"] == "done":
            send_text_test(chat)
        return
    kind, _, jid = q["data"].partition(":")
    if kind == "vid":
        tg("answerCallbackQuery", callback_query_id=q["id"], text="Video yeniden hazırlanıyor…")
        make_video(chat, jid)
        return
    if kind in ("vok", "vno"):
        try:
            api("POST", f"/api/voice/{jid}/{'select' if kind == 'vok' else 'reject'}", json={"actor": "telegram"})
            result = "Yephiel'in sesi bu oldu ✅" if kind == "vok" else "Atıldı ❌"
        except httpx.HTTPStatusError as e:
            result = f"Olmadı: {e.response.text[:150]}"
        tg("answerCallbackQuery", callback_query_id=q["id"], text=result)
        tg("editMessageReplyMarkup", chat_id=chat, message_id=q["message"]["message_id"],
           reply_markup={"inline_keyboard": []})
        if kind == "vok":
            say(chat, f"🎙 {result}. Artık /video ile video hazırlanabilir.")
        return
    if kind == "img":
        tg("answerCallbackQuery", callback_query_id=q["id"], text="Yeni görsel üretiliyor…")
        make_image(chat, jid)
        return
    if kind in ("rok", "rno"):
        ok = kind == "rok"
        try:
            api("POST", f"/api/references/{jid}/{'approve' if ok else 'reject'}", json={"actor": "telegram"})
            result = "Sete eklendi ✅" if ok else "Atıldı ❌"
        except httpx.HTTPStatusError as e:
            result = f"Olmadı: {e.response.text[:150]}"
        tg("answerCallbackQuery", callback_query_id=q["id"], text=result)
        tg("editMessageReplyMarkup", chat_id=chat, message_id=q["message"]["message_id"],
           reply_markup={"inline_keyboard": []})
        return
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


NOTIFY_EVENTS = {
    "visual_error": "⚠️ Görsel hattında sorun",
    "image_failed": "⚠️ Yüz eşleşmedi, görsel onaya gönderilmedi",
    "candidates_ready": "🖼 Referans adayları hazır",
    "lora_training_started": "🧠 LoRA eğitimi ücretsiz GPU'da başladı",
    "lora_ready": "🎉 Yephiel'in LoRA modeli hazır! Artık /gorsel ve /test kullanılabilir",
    "lora_training_failed": "⚠️ LoRA eğitimi başarısız",
    "threshold_set": "🎯 Yüz eşiği güncellendi",
    "voice_candidates_ready": "🎙 Aday sesler hazır",
    "voice_error": "⚠️ Ses üretiminde sorun",
    "short_failed": "⚠️ Video hazırlanamadı",
    "video_error": "⚠️ Video hattında sorun",
    "video_info": "ℹ️ Video",
    "text_test_ready": "📝 Kör metin testi hazır: /metin",
    "text_provider_chosen": "✅ Metin modeli seçildi",
    "week_planned": "🗓 Haftalık plan hazır",
}


def notify_new(seen: set, state: dict):
    if not OWNER:
        return
    try:
        js = api("GET", "/api/jobs", params={"status": "awaiting_approval"})
        for j in js:
            if j["id"] not in seen:
                seen.add(j["id"])
                send_job(OWNER, j)
        for a in api("GET", "/api/references", params={"status": "candidate"}):
            if a["id"] not in state["refs"]:
                state["refs"].add(a["id"])
                send_candidate(OWNER, a)
        for a in api("GET", "/api/voice/candidates", params={"status": "candidate"}):
            if a["id"] not in state["voices"]:
                state["voices"].add(a["id"])
                send_voice_candidate(OWNER, a)
        evs = api("GET", "/api/events", params={"limit": 200})
        new = [e for e in evs if e["id"] > state["last_event"]]
        if state["last_event"] >= 0:  # ilk turda eski olayları tekrar gönderme
            for e in reversed(new):
                if e["action"] in NOTIFY_EVENTS:
                    say(OWNER, f"{NOTIFY_EVENTS[e['action']]}" + (f" #{e['job_id']}" if e["job_id"] else "")
                        + (f"\n{esc(e['detail'])}" if e["detail"] else ""))
        if evs:
            state["last_event"] = max(state["last_event"], max(e["id"] for e in evs), 0)
        else:
            state["last_event"] = max(state["last_event"], 0)
    except httpx.HTTPError as e:
        print("bildirim hatası:", e)


def main():
    if not TOKEN:
        print("TELEGRAM_BOT_TOKEN yok; bot bekliyor.")
        while True:
            time.sleep(3600)
    offset, seen, last_check = 0, SEEN, 0.0
    state = {"refs": set(), "voices": set(), "last_event": -1}
    tg("setMyCommands", commands=[
        {"command": "ozet", "description": "Durum özeti"},
        {"command": "onay", "description": "Onay bekleyenler"},
        {"command": "yeni", "description": "Yeni içerik fikri"},
        {"command": "yuz", "description": "Yüz seti ve LoRA durumu"},
        {"command": "aday", "description": "Referans adayları üret"},
        {"command": "lora", "description": "LoRA eğitimi"},
        {"command": "gorsel", "description": "İçerik için görsel üret"},
        {"command": "test", "description": "20 test görseli (Faz 2 kapanış)"},
        {"command": "esik", "description": "Yüz eşiğini seçimlerime göre ayarla"},
        {"command": "video", "description": "60 sn'lik video hazırla (/video konu)"},
        {"command": "ses", "description": "Yephiel'in sesi (/ses aday)"},
        {"command": "hafta", "description": "Haftalık içerik planı"},
        {"command": "metin", "description": "Metin modeli kör testi"},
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
                notify_new(seen, state)
                last_check = time.time()
        except Exception as e:
            print("hata:", e)
            time.sleep(5)


if __name__ == "__main__":
    main()
