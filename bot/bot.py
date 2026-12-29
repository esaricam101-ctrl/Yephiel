"""YEPHIEL Telegram botu: telefondan onay ve durum.

Komutlar:
  /start  -> sohbet numaranı gösterir (TELEGRAM_OWNER_CHAT_ID için)
  /ozet   -> bekleyen, onaylı, yayındaki içerik ve bu ayki harcama
  /onay   -> onay bekleyen içerikleri butonlarla listeler
  /yeni <konu> -> yeni içerik fikri ekler
  /reklam <no> <marka> -> içeriği o markanın reklamı yapar ("Reklam · Marka" ibaresi kendiliğinden eklenir);
                  /reklam <no> kapat -> reklam olmaktan çıkarır
  /sponsor -> kayıtlı markalar, ürün fotoğrafları ve kanıtlı iddialar
  /sponsor kanit <marka> | <ifade>, <ifade> -> kanıtını gördüğün iddialar (listeyi yeniler)
  /sponsor sil <fotoğraf no> -> ürün fotoğrafını siler
  Markanın ürün fotoğrafını "urun Marka | ürün adı" açıklamasıyla gönderirsen reklamlarında o fotoğraf kullanılır.
Faz 2 (görsel ve yüz):
  /gorsel <no> -> o içerik için görsel üretir (yüz kontrolünden geçeni gönderir)
  /yuz         -> yüz seti, LoRA, eşik ve harcama durumu
  /aday [sayı] -> referans setini büyütmek için aday görseller üretir (ücretsiz GPU)
  /lora        -> LoRA durumunu gösterir; /lora egit eğitimi sıraya koyar
Görsel işleri Kaggle'ın ücretsiz GPU'sunda (iş başına ~15-30 dk) ya da Mac mini'de sırayla çalışır. Para harcanmaz.
  /test        -> Faz 2 kapanış testi: 20 görsel üretir, hepsi onayına gelir
  /esik        -> senin "bu o / değil" seçimlerine göre yüz eşiğini ayarlar
  Bota bir fotoğraf gönderirsen yüz benzerliğini ölçer (ücretsiz).
Faz 3 (ses, video, içerik motoru):
  /ses            -> Yephiel'in sesi; /ses aday [tarif] -> aday sesler üretir, birini seçersin
  /video <konu>   -> 60 sn'lik dikey video (Shorts/Reels) hazırlar; /video 12 -> 12 numaralı içerik için
  /video durum    -> hazırlanan videoların aşaması
  /hafta          -> önümüzdeki 7 günün içerik planını yazar
  /metin          -> metin modeli kör testi (/metin test başlatır, A/B/C... oylarsın)
Faz 4 (yayın ve analitik):
  /baglan        -> Instagram+Facebook, YouTube, TikTok hesaplarını bağlama linkleri ve durumları
  /yayin         -> sıradaki ve son yayınlar (linkleriyle)
  /yayinla <no>  -> onaylı içeriği hemen yayınla (hata alanı tekrar dener); /iptal <no> -> planı iptal et
  /analiz        -> son 30 günün sayıları; /analiz rapor -> haftalık yorumlu rapor
Faz 5 (tam otomasyon ve öğrenme):
  /otopilot      -> oto pilot durumu; /otopilot ac | kapat
  /strateji      -> bu haftanın strateji notu; /strateji yenile -> şimdi yeniden yaz
  /trend <konu>  -> gündem konusu ekle (7 gün); /trend -> seçilmiş trendler; /trend yenile | temizle
  /ogren         -> sistemin istatistiklerden öğrendikleri (iyi saat, format, konu)
  /kalite <no>   -> içeriğin metnini kalite kontrolden geçirir
  /dongu         -> haftalık döngüyü şimdi çalıştır (istatistik, rapor, öğrenme, trend, strateji, plan)
Faz 6 (ölçekleme):
  /karakter      -> karakterler; /karakter <kimlik> -> o karakterle çalış
  /karakter yeni <kimlik> <Ad> | <tarif> -> yeni karakter; /karakter durdur|baslat <kimlik>
  Fotoğrafı "ref" açıklamasıyla gönderirsen seçili karakterin yüz referansına eklenir.
  /gelir         -> gelir özeti; /gelir 1500 TL sponsor Kahve markası -> gelir ekle
  /yedek         -> veri yedeği (dosya olarak gelir); /yedek tam -> görseller dahil (50 MB'a kadar)
  Her pazar 22:00 veri yedeği kendiliğinden gelir.
Onayladığın içerik zamanı gelince otomatik yayınlanır. Hesabı bağlı olmayan platform için dosya buraya gelir.
Yeni bir içerik onaya düştüğünde, aday görsel geldiğinde veya bir hata olduğunda
bot kendiliğinden haber verir.
Sadece sahibin sohbetinden gelen mesajlara cevap verir.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import httpx

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
OWNER = os.environ.get("TELEGRAM_OWNER_CHAT_ID", "").strip()
API = os.environ.get("YEPHIEL_API", "http://api:8000")
ADMIN = os.environ.get("ADMIN_TOKEN", "")
TG = f"https://api.telegram.org/bot{TOKEN}"
H = {"Authorization": f"Bearer {ADMIN}"}
CUR = {"cid": os.environ.get("BOT_CHARACTER", "yephiel"), "names": {}}  # Faz 6: seçili karakter
TR_OFFSET = timedelta(hours=3)  # Türkiye saati (yaz saati yok)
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


def api(method, path, cid=None, **kw):
    """API çağrısı. Seçili karakter (ya da cid) her çağrıya eklenir."""
    cid = cid or CUR["cid"]
    params = dict(kw.pop("params", None) or {})
    params.setdefault("character_id", cid)
    body = kw.get("json")
    if isinstance(body, dict) and "character_id" not in body and not path.startswith("/api/autopilot/"):
        kw["json"] = {**body, "character_id": cid}
    r = httpx.request(method, f"{API}{path}", headers=H, timeout=300, params=params, **kw)
    r.raise_for_status()
    if "json" not in r.headers.get("content-type", ""):
        return r
    return r.json()


def document(chat, data: bytes, name: str, caption: str = ""):
    r = httpx.post(f"{TG}/sendDocument", data={"chat_id": chat, "caption": caption[:1024], "parse_mode": "HTML"},
                   files={"document": (name, data, "application/gzip")}, timeout=300)
    r.raise_for_status()


def tg_file(m) -> bytes:
    file_id = m["photo"][-1]["file_id"]
    info = tg("getFile", file_id=file_id)["result"]
    return httpx.get(f"https://api.telegram.org/file/bot{TOKEN}/{info['file_path']}", timeout=60).content


def job_text(j) -> str:
    t = f"<b>#{j['id']}</b> · {j['format']} · {', '.join(j['platforms'])}\n<b>{esc(j['topic'])}</b>"
    if j.get("caption"):
        t += f"\n\n{esc(j['caption'])[:900]}"
    if j.get("sponsor"):
        t += f"\n\n💼 Reklam · {esc(j['sponsor'])}"
    if j.get("face_score") is not None:
        t += f"\n\nYüz benzerliği: {j['face_score'] * 100:.0f}%"
    if j.get("note"):
        t += f"\n{esc(j['note'])[:300]}"
    if len(CUR["names"]) > 1 and j.get("character_id"):
        t = f"👤 {esc(CUR['names'].get(j['character_id'], j['character_id']))}\n" + t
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
        f"GPU: {esc(s['gpu'])} · {'hazır' if s['gpu_configured'] else 'henüz ayarlı değil'}",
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


def product_photo(chat, m, arg):
    """Fotoğraf açıklaması "urun Marka | ürün adı": markanın gerçek ürün fotoğrafı olarak kaydedilir."""
    name, _, label = (x.strip() for x in arg.partition("|"))
    if not name:
        say(chat, "Fotoğrafın açıklaması şöyle olmalı: urun Marka | ürün adı")
        return
    s = api_try(chat, "POST", "/api/sponsors/photos", content=tg_file(m),
                params={"sponsor": name, "label": label, "actor": "telegram"})
    if s:
        say(chat, f"✅ Ürün fotoğrafı eklendi. <b>{esc(s['name'])}</b> için toplam {len(s['photos'])} fotoğraf var.\n"
                  f"Hazır bir içeriğe eklemek için: /reklam &lt;no&gt; {esc(s['name'])}")


SPONSOR_HELP = ("Ürün fotoğrafı eklemek için fotoğrafı <b>urun Marka | ürün adı</b> açıklamasıyla gönder.\n"
                "Kanıtını gördüğün iddialar: /sponsor kanit Marka | ifade, ifade\nFotoğraf silmek: /sponsor sil 3")


def sponsor_text(s) -> str:
    pics = ", ".join(f"{p['id']}: {p['label'] or 'adsız'}" for p in s["photos"])
    return (f"💼 <b>{esc(s['name'])}</b>\nÜrün fotoğrafları: {esc(pics) or 'yok (reklamda ürün görünmez)'}\n"
            f"Kanıtlı iddialar: {esc(', '.join(s['proven_claims'])) or 'yok'}")


def sponsor(chat, arg):
    word, _, rest = arg.partition(" ")
    if word.lower() in ("kanit", "kanıt") and "|" in rest:
        name, _, claims = (x.strip() for x in rest.partition("|"))
        s = api_try(chat, "POST", "/api/sponsors/claims", json={"sponsor": name, "claims": claims, "actor": "telegram"})
        if s:
            say(chat, sponsor_text(s))
    elif word.lower() == "sil" and rest.strip().isdigit():
        s = api_try(chat, "DELETE", f"/api/sponsors/photos/{rest.strip()}", params={"actor": "telegram"})
        if s:
            say(chat, "Fotoğraf silindi.\n" + sponsor_text(s))
    else:
        rows = api_try(chat, "GET", "/api/sponsors")
        if rows is not None:
            text = "\n\n".join(map(sponsor_text, rows)) or "Henüz sponsor kaydı yok."
            say(chat, (text if len(text) < 3500 else "Kayıt çok; tam liste panelde, Pilot sekmesinde.") + "\n\n" + SPONSOR_HELP)


def face_check_photo(chat, m):
    word, _, rest = (m.get("caption") or "").strip().partition(" ")
    if word.lower() in ("urun", "ürün"):
        product_photo(chat, m, rest)
        return
    data = tg_file(m)
    if (m.get("caption") or "").strip().lower().startswith("ref"):  # Faz 6: yüz referansı ekle
        r = httpx.post(f"{API}/api/characters/{CUR['cid']}/references", headers=H, content=data,
                       params={"actor": "telegram"}, timeout=60)
        if r.status_code != 201:
            say(chat, f"Eklenemedi: {esc(r.text[:200])}")
            return
        a = r.json()
        say(chat, f"✅ {esc(CUR['cid'])} için referans eklendi (toplam {a['total']})."
            + (f"\n⚠️ {esc(a['warning'])}" if a.get("warning") else "")
            + ("" if a["ready"] else f"\nEn az 5 referans gerekli; {5 - a['total']} tane daha gönder."))
        return
    r = httpx.post(f"{API}/api/face/score", headers=H, content=data, timeout=60,
                   params={"character_id": CUR["cid"]})
    if r.status_code != 200:
        say(chat, f"Ölçülemedi: {esc(r.text[:200])}")
        return
    s = r.json()
    if s["score"] is None:
        say(chat, "Bu fotoğrafta yüz bulamadım.")
    else:
        say(chat, f"Yüz benzerliği: <b>{s['score'] * 100:.0f}%</b> (eşik {s['threshold'] * 100:.0f}%) → "
                  + ("Yephiel ✅" if s["passes"] else "Yephiel değil ❌"))


def set_sponsor(chat, arg):
    jid, _, brand = arg.partition(" ")
    brand = brand.strip()
    if not jid.isdigit() or not brand:
        say(chat, "Kullanım: /reklam 12 Marka Adı\nReklam olmaktan çıkarmak için: /reklam 12 kapat")
        return
    off = brand.lower() == "kapat"
    r = api_try(chat, "POST", f"/api/jobs/{jid}/sponsor", json={"sponsor": "" if off else brand,
                                                               "actor": "telegram"})
    if not r:
        return
    if off:
        t = f"#{jid} artık reklam değil."
    else:
        t = (f"💼 #{jid} artık <b>{esc(brand)}</b> reklamı. \"Reklam · {esc(brand)}\" ibaresini açıklamanın başına "
             "ve videonun üzerine kendim yazarım.")
    if r["remaking_video"]:
        t += "\nVideo bu ibareyle yeniden birleştiriliyor, birkaç dakikada onayına gelir."
        SEEN.discard(int(jid))
    if not off and not r["remaking_video"] and r.get("note", "").startswith("📦"):
        t += "\n" + esc(r["note"].split(" · ")[0])
    if r["ad_issues"]:
        t += "\n⚠️ Bu haliyle yayınlanmaz: " + esc("; ".join(r["ad_issues"]))
    say(chat, t)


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
    if handle_visual(chat, text) or handle_video(chat, text) or handle_publish(chat, text) \
            or handle_auto(chat, text) or handle_scale(chat, text):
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
    elif text.startswith("/sponsor"):
        sponsor(chat, text.removeprefix("/sponsor").strip())
    elif text.startswith("/reklam"):
        set_sponsor(chat, text.removeprefix("/reklam").strip())
    else:
        say(chat, "Komutlar: /ozet, /onay, /yeni &lt;konu&gt;, /reklam &lt;no&gt; &lt;marka&gt;, /sponsor\nGörsel ve yüz: /yuz, /aday, /lora, "
                  "/gorsel &lt;no&gt;, /test, /esik\nSes ve video: /ses, /video &lt;konu&gt;, /hafta, /metin\n"
                  "Yayın: /baglan, /yayin, /yayinla &lt;no&gt;, /iptal &lt;no&gt;, /analiz\n"
                  "Oto pilot: /otopilot, /strateji, /trend &lt;konu&gt;, /ogren, /kalite &lt;no&gt;, /dongu\n"
                  "Ölçek: /karakter, /gelir, /yedek\n"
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
        say(chat, f"#{jid} görsel sırasına girdi. Kaggle'da yaklaşık 15-30 dk, Mac mini'de daha kısa sürer; yüz kontrolünden "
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


# ---------- Faz 4: yayın ve analitik ----------
PLAT_TR = {"instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube", "tiktok": "TikTok"}
POST_TR = {"queued": "sırada", "processing": "yükleniyor", "published": "yayında", "private": "gizli yüklendi",
           "inbox": "TikTok'ta taslak", "manual": "elle yüklenecek", "failed": "olmadı", "cancelled": "iptal"}


def when_tr(iso) -> str:
    if not iso:
        return ""
    t = datetime.fromisoformat(iso)
    if t <= datetime.now(timezone.utc) + timedelta(minutes=1):
        return "hemen"
    return (t + timedelta(hours=3)).strftime("%d.%m %H:%M")  # İstanbul saati (UTC+3, yaz saati yok)


def say_schedule(chat, jid, head="Onaylandı ✅"):
    ps = api_try(chat, "GET", "/api/posts", params={"job_id": jid}) or []
    rows = [f"{PLAT_TR.get(p['platform'], p['platform'])}: {when_tr(p['due_at'])}" for p in ps
            if p["status"] == "queued"]
    buttons = [[{"text": "🚀 Hemen yayınla", "callback_data": f"pub:{jid}"},
                {"text": "⏸ Yayını iptal et", "callback_data": f"unp:{jid}"}]]
    say(chat, f"#{jid}: {head}\nYayın planı:\n" + ("\n".join(rows) or "-"), buttons)


def publish_now(chat, jid):
    r = api_try(chat, "POST", f"/api/jobs/{jid}/publish", json={"actor": "telegram"})
    if r:
        names = ", ".join(PLAT_TR.get(p["platform"], p["platform"]) for p in r["posts"])
        say(chat, f"#{jid} yayına gidiyor: {names}. Videolarda platformun işlemesi birkaç dakika sürer; "
                  "bitince haber veririm.")


def cancel_publish(chat, jid):
    r = api_try(chat, "POST", f"/api/jobs/{jid}/unschedule", json={"actor": "telegram"})
    if r:
        say(chat, f"#{jid}: {r['cancelled']} yayın iptal edildi. İstediğinde: /yayinla {jid}")


def accounts_text(accs) -> tuple[str, list]:
    lines, buttons = ["<b>Bağlı hesaplar</b>"], []
    for a in accs:
        if a["connected"]:
            line = f"✅ {esc(a['name'])}"
            if a["problem"]:
                line += f"\n   ⚠️ {esc(a['problem'][:150])}"
        elif not a["configured"]:
            line = f"⚪ {a['label']}: uygulama anahtarları girilmemiş (rehber: docs/FAZ4.md)"
        else:
            line = f"🔗 {a['label']}: bağlı değil"
        lines.append(line)
        if a["configured"] and a["connect_url"]:
            label = "hesabını bağla" if (not a["connected"] or a["problem"]) else "yeniden bağla"
            buttons.append([{"text": f"{a['label']}: {label}", "url": a["connect_url"]}])
    lines.append("\nBağlantılar 1 saat geçerli. Girişi platformun kendi sayfasında yaparsın; şifren bize gelmez.")
    return "\n".join(lines), buttons


def analytics_text(a) -> str:
    lines = [f"<b>Son {a['days']} gün</b>"]
    for plat, t in a["totals"].items():
        lines.append(f"{PLAT_TR.get(plat, plat)}: {t['posts']} gönderi · 👁 {t['views']} · ❤️ {t['likes']} · "
                     f"💬 {t['comments']} · 🔁 {t['shares']}" + (f" · 🔖 {t['saves']}" if t["saves"] else ""))
    for plat, f in a["followers"].items():
        lines.append(f"{PLAT_TR.get(plat, plat)} takipçi: {f['now']} ({f['change']:+d})")
    if a["top"]:
        lines.append("\n<b>En iyiler</b>")
        for x in a["top"][:3]:
            lines.append(f"#{x['job_id']} {PLAT_TR.get(x['platform'], '')} {esc(x['topic'][:40])}: "
                         f"👁 {x['views'] or 0}")
    if len(lines) == 1:
        lines.append("Henüz istatistik yok (yayından birkaç saat sonra gelir).")
    return "\n".join(lines)


def post_line(p) -> str:
    t = f"#{p['job_id']} {PLAT_TR.get(p['platform'], p['platform'])}: {POST_TR.get(p['status'], p['status'])}"
    if p["url"]:
        t += f" <a href=\"{esc(p['url'])}\">aç</a>"
    if p["status"] == "failed":
        t += f"\n   {esc(p['error'][:120])}"
    return t


def handle_publish(chat, text) -> bool:
    cmd, _, arg = text.partition(" ")
    arg = arg.strip().lstrip("#")
    if cmd == "/baglan":
        accs = api_try(chat, "GET", "/api/accounts")
        if accs:
            msg, buttons = accounts_text(accs)
            say(chat, msg, buttons)
    elif cmd == "/yayin":
        s = api_try(chat, "GET", "/api/publish/status")
        if s:
            up = [post_line(p) + f" ({when_tr(p['due_at'])})" for p in s["upcoming"]]
            rec = [post_line(p) for p in s["recent"][:10]]
            say(chat, "<b>Sırada</b>\n" + ("\n".join(up) or "yok") + "\n\n<b>Son yayınlar</b>\n"
                + ("\n".join(rec) or "yok"))
    elif cmd == "/yayinla":
        if arg.isdigit():
            publish_now(chat, arg)
        else:
            say(chat, "Kullanım: /yayinla 12  (onaylı içerik numarası)")
    elif cmd == "/iptal":
        if arg.isdigit():
            cancel_publish(chat, arg)
        else:
            say(chat, "Kullanım: /iptal 12")
    elif cmd == "/analiz":
        if arg == "rapor":
            say(chat, "Sayılar toplanıyor ve yorumlanıyor…")
            r = api_try(chat, "POST", "/api/analytics/report", json={"actor": "telegram"})
            if r:
                say(chat, f"<b>Haftalık rapor</b>\n{esc(r['text'])}")
        else:
            a = api_try(chat, "GET", "/api/analytics", params={"days": 30})
            if a:
                say(chat, analytics_text(a) + "\n\nYorumlu rapor için: /analiz rapor")
    else:
        return False
    return True


# ---------- Faz 5: oto pilot ve ajanlar ----------
def strategy_text(st) -> str:
    if not st:
        return "Henüz strateji notu yok. Her pazar 19:30'da yazılır; şimdi için: /strateji yenile"
    mix = st.get("mix") or {}
    lines = [f"<b>Bu haftanın stratejisi</b> ({esc(st.get('provider'))})", esc(st.get("summary")),
             f"🎯 Hedef: {esc(st.get('goal'))}",
             f"Karışım: {mix.get('short', 0)} video, {mix.get('photo', 0)} fotoğraf"
             + (f", {mix['carousel']} carousel" if mix.get("carousel") else "")]
    for k, label in (("focus", "Odak"), ("avoid", "Kaçın"), ("experiments", "Denemeler")):
        if st.get(k):
            lines.append(f"{label}: " + "; ".join(esc(x) for x in st[k]))
    if st.get("trends"):
        lines.append("Gündemden: " + "; ".join(esc(x) for x in st["trends"]))
    return "\n".join(lines)


def trends_text(t) -> str:
    sel = (t.get("selected") or {}).get("items", [])
    man = t.get("manual") or []
    lines = ["<b>Seçilmiş trendler</b> (karaktere uygun olanlar)"]
    lines += [f"• {esc(i['topic'])} — {esc(i['angle'])} <i>({esc(i['source'])})</i>" for i in sel] or ["yok"]
    lines.append("\n<b>Senin girdiklerin</b> (7 gün geçerli)")
    lines += [f"• {esc(i['text'])}" for i in man] or ["yok"]
    src = (t.get("selected") or {}).get("sources")
    if src:
        lines.append("\nKaynaklar: " + ", ".join(f"{k}: {esc(v)}" for k, v in src.items()))
    lines.append("Eklemek için: /trend konu · yeniden seçmek için: /trend yenile")
    return "\n".join(lines)


def handle_auto(chat, text) -> bool:
    cmd, _, arg = text.partition(" ")
    arg = arg.strip()
    if cmd == "/otopilot":
        if arg in ("ac", "aç", "kapat"):
            api_try(chat, "POST", "/api/autopilot/toggle", json={"on": arg != "kapat", "actor": "telegram"})
        s = api_try(chat, "GET", "/api/autopilot")
        if s:
            d = s.get("daily_runs") or {}
            w = s.get("weekly_run") or {}
            q = s.get("quality") or {}
            say(chat, f"<b>Oto pilot: {'AÇIK ✅' if s['enabled'] else 'KAPALI ⏸'}</b>\n"
                      f"Bugünkü fotoğraf: {esc((d.get('photo') or {}).get('date', 'henüz yok'))}\n"
                      f"Bugünkü video: {esc((d.get('short') or {}).get('date', 'henüz yok'))}\n"
                      f"Son haftalık döngü: {esc(w.get('week', 'henüz yok'))}\n"
                      f"Kalite kontrol (30 gün): {q.get('passed', 0)} geçti, {q.get('flagged', 0)} uyarı\n"
                      "Kapatmak/açmak için: /otopilot kapat · /otopilot ac")
    elif cmd == "/strateji":
        if arg == "yenile":
            say(chat, "Strateji yazılıyor…")
            st = api_try(chat, "POST", "/api/strategy", json={"actor": "telegram"})
        else:
            st = (api_try(chat, "GET", "/api/strategy") or {}).get("strategy")
        say(chat, strategy_text(st))
    elif cmd == "/trend":
        if arg == "yenile":
            say(chat, "Gündem toplanıyor ve eleniyor…")
            api_try(chat, "POST", "/api/trends/refresh", json={"actor": "telegram"})
        elif arg == "temizle":
            api_try(chat, "DELETE", "/api/trends")
        elif arg:
            if api_try(chat, "POST", "/api/trends", json={"text": arg, "actor": "telegram"}):
                say(chat, f"Eklendi: {esc(arg)}. Bir sonraki planda/videoda kullanılır (/trend yenile ile hemen).")
            return True
        t = api_try(chat, "GET", "/api/trends")
        if t:
            say(chat, trends_text(t))
    elif cmd == "/ogren":
        r = api_try(chat, "POST", "/api/learning/run", json={"actor": "telegram"})
        if r:
            say(chat, "<b>Öğrenilenler</b>\n" + esc(r["text"]))
    elif cmd == "/kalite":
        if not arg.lstrip("#").isdigit():
            say(chat, "Kullanım: /kalite 12")
            return True
        r = api_try(chat, "POST", f"/api/jobs/{arg.lstrip('#')}/review")
        if r:
            score = f"{r['score']:.0f}/10" if r["score"] is not None else "puan yok (metin modeli yok)"
            say(chat, f"{'✅ Geçti' if r['ok'] else '⚠️ Sorun var'} · {score}\n"
                + "\n".join(f"• {esc(i)}" for i in r["issues"]))
    elif cmd == "/dongu":
        say(chat, "Haftalık döngü çalışıyor (birkaç dakika sürebilir)…")
        r = api_try(chat, "POST", "/api/autopilot/weekly",
                    json={"actor": "telegram", "force": True, "character_id": CUR["cid"]})
        if r:
            say(chat, "<b>Haftalık döngü</b>\n" + "\n".join(f"{esc(k)}: {esc(v)}" for k, v in r[0]["steps"].items()))
    else:
        return False
    return True


# ---------- Faz 6: karakterler, gelir, yedek ----------
def refresh_names():
    try:
        CUR["names"] = {c["id"]: c["name"] for c in api("GET", "/api/characters/overview") if c["active"]}
    except httpx.HTTPError:
        pass


def send_backup(chat, cid, full=False):
    try:
        r = api("GET", "/api/export", cid=cid, params={"media": "true" if full else "false"})
    except httpx.HTTPError as e:
        say(chat, f"Yedek alınamadı: {esc(e)}")
        return
    data = r.content
    name = r.headers.get("content-disposition", "").split("filename=")[-1].strip('"') or f"{cid}.tar.gz"
    if len(data) > 49 * 1024 * 1024:
        say(chat, f"Paket {len(data) // 1048576} MB; Telegram sınırı 50 MB. Panelden indir: Pilot > Tam paketi indir.")
        return
    try:
        document(chat, data, name, f"💾 {esc(cid)} {'tam' if full else 'veri'} yedeği. Saklaman yeterli; yeni "
                                   "sunucuda panelden geri yüklenir.")
    except httpx.HTTPError as e:
        say(chat, f"Yedek gönderilemedi: {esc(e)}")


def handle_scale(chat, text) -> bool:
    cmd, _, arg = text.partition(" ")
    arg = arg.strip()
    if cmd == "/karakter":
        sub, _, rest = arg.partition(" ")
        if sub == "yeni":
            head, _, desc = rest.partition("|")
            cid, _, name = head.strip().partition(" ")
            if not cid:
                say(chat, "Kullanım: /karakter yeni mira Mira | 24 yaşında, Kadıköy'de yaşayan, kahve ve müzik "
                          "seven bir kadın; kısa siyah saç")
                return True
            say(chat, "Karakter tasarlanıyor…")
            d = api_try(chat, "POST", "/api/characters", json={"id": cid.lower(), "name": name.strip(),
                                                              "description": desc.strip(), "actor": "telegram"})
            if d:
                CUR["cid"] = d["id"]
                refresh_names()
                p = d.get("personality") or {}
                say(chat, f"✅ <b>{esc(d['name'])}</b> ({esc(d['id'])}) eklendi ve seçildi.\nTon: {esc(p.get('tone'))}\n"
                          f"Görünüş: {esc((d.get('look') or {}).get('prompt_en'))}\n\nSıradaki adımlar:\n"
                          "1) Yüzü için en az 5 fotoğrafı <b>ref</b> açıklamasıyla gönder (gerçek bir kişinin "
                          "fotoğrafı olmasın)\n2) /aday ile aday görseller, /lora egit\n3) /ses aday\n"
                          "4) /baglan ile kendi hesapları")
        elif sub in ("durdur", "baslat", "başlat"):
            cid = rest.strip()
            r = api_try(chat, "POST", f"/api/characters/{cid}/active",
                        json={"active": sub != "durdur", "actor": "telegram"})
            if r:
                refresh_names()
                say(chat, f"{esc(cid)}: {'çalışıyor ✅' if r['active'] else 'durduruldu ⏸ (otomatik işler atlanır)'}")
        elif sub:
            cs = api_try(chat, "GET", "/api/characters/overview") or []
            if any(c["id"] == sub for c in cs):
                CUR["cid"] = sub
                say(chat, f"Artık <b>{esc(sub)}</b> ile çalışıyorsun. Komutlar bu karakter için geçerli.")
            else:
                say(chat, "Böyle bir karakter yok. Liste için: /karakter")
        else:
            cs = api_try(chat, "GET", "/api/characters/overview") or []
            lines = [f"{'👉 ' if c['id'] == CUR['cid'] else ''}<b>{esc(c['name'])}</b> ({esc(c['id'])}) · "
                     f"{'aktif' if c['active'] else 'durdu'} · {c['references']} referans · "
                     f"LoRA {'var' if c['lora'] else 'yok'} · {c['jobs']} içerik" for c in cs]
            say(chat, "<b>Karakterler</b>\n" + "\n".join(lines) + "\n\nSeçmek: /karakter kimlik · Yeni: "
                      "/karakter yeni kimlik Ad | tarif")
    elif cmd == "/gelir":
        if arg:
            r = api_try(chat, "POST", "/api/revenue/text", json={"text": arg, "actor": "telegram"})
            if r:
                say(chat, f"✅ Kaydedildi: {r['amount']:g} {esc(r['currency'])} · {esc(r['source_tr'])}"
                    + (f" · {esc(r['note'])}" if r["note"] else ""))
        s = api_try(chat, "GET", "/api/revenue")
        if s:
            say(chat, s["text"] + "\n\nEklemek için: /gelir 1500 TL sponsor Marka adı")
    elif cmd == "/yedek":
        say(chat, "Yedek hazırlanıyor…")
        send_backup(chat, CUR["cid"], full=arg == "tam")
    else:
        return False
    return True


def weekly_backup(state: dict):
    """Her pazar 22:00 (Türkiye) tüm aktif karakterlerin veri yedeği sahibe belge olarak gelir."""
    now = datetime.now(timezone.utc) + TR_OFFSET
    week = now.strftime("%G-%V")
    if now.weekday() != 6 or now.hour < 22 or state.get("backup_week") == week:
        return
    state["backup_week"] = week
    for cid in CUR["names"] or [CUR["cid"]]:
        send_backup(OWNER, cid)


def send_manual(chat, jid, platforms):
    """Hesap bağlı değilse: dosya + açıklama gelir, sen platform uygulamasından yüklersin."""
    try:
        j = api("GET", f"/api/jobs/{jid}")
    except httpx.HTTPError as e:
        say(chat, f"#{jid} dosyası alınamadı: {esc(e)}")
        return
    cap = (f"📤 <b>Elle yükle: {esc(platforms)}</b> (#{jid})\nHesap bağlı olmadığı için dosya burada. "
           "Kaydet, uygulamadan paylaş; açıklamayı alttaki mesajdan kopyala. Bağlamak için: /baglan")
    try:
        if j.get("video_url"):
            video(chat, media(j["video_url"]), cap)
        elif j.get("image_url"):
            photo(chat, media(j["image_url"]), cap)
    except httpx.HTTPError as e:
        say(chat, f"#{jid} dosyası gönderilemedi: {esc(e)}")
    if j.get("caption"):
        say(chat, f"<code>{esc(j['caption'][:3500])}</code>")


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
    if kind in ("pub", "unp"):
        tg("answerCallbackQuery", callback_query_id=q["id"], text="Tamam")
        tg("editMessageReplyMarkup", chat_id=chat, message_id=q["message"]["message_id"],
           reply_markup={"inline_keyboard": []})
        if kind == "pub":
            publish_now(chat, jid)
        else:
            cancel_publish(chat, jid)
        return
    action = "approve" if kind == "ok" else "reject"
    job = None
    try:
        job = api("POST", f"/api/jobs/{jid}/{action}", json={"actor": "telegram"})
        result = "Onaylandı ✅" if kind == "ok" else "Reddedildi ❌"
    except httpx.HTTPStatusError as e:
        result = f"Olmadı: {e.response.text[:200]}"
    tg("answerCallbackQuery", callback_query_id=q["id"], text=result)
    tg("editMessageReplyMarkup", chat_id=chat, message_id=q["message"]["message_id"],
       reply_markup={"inline_keyboard": []})
    if job and job.get("status") == "scheduled":
        say_schedule(chat, jid, result)
    else:
        say(chat, f"#{jid}: {result}" + (f"\n{esc(job['note'])}" if job and job.get("note") else ""))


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
    "published": "🚀 Yayınlandı",
    "publish_failed": "⚠️ Yayın olmadı (tekrar denemek için /yayinla numara)",
    "publish_error": "⚠️ Yayın sırasında sorun",
    "publish_skipped": "ℹ️ Yayınlanmadı",
    "account_connected": "🔗 Hesap bağlandı",
    "analytics_report": "📊 Haftalık rapor",
    # Faz 5
    "strategy_ready": "🧭 Haftanın stratejisi",
    "weekly_loop": "🔁 Haftalık döngü bitti",
    "autopilot_catchup": "🛟 Oto pilot telafi",
    "autopilot_error": "⚠️ Oto pilot",
    "approval_reminder": "⏰ Onay bekleyenler",
    "watchdog": "🛟 Bekçi",
    "learned": "🧠 Öğrenme",
    # Faz 6
    "character_created": "👤 Yeni karakter",
    "backup_restored": "💾 Yedek geri yüklendi",
    "revenue_added": "💰 Gelir eklendi",
}


def notify_new(seen: set, state: dict):
    """Tüm aktif karakterler için yeni onaylar, adaylar ve olaylar."""
    if not OWNER:
        return
    refresh_names()
    ids = list(CUR["names"]) or [CUR["cid"]]
    many = len(ids) > 1
    try:
        newest = state["last_event"]
        for cid in ids:
            tag = f"👤 {esc(CUR['names'].get(cid, cid))} · " if many else ""
            for j in api("GET", "/api/jobs", cid=cid, params={"status": "awaiting_approval"}):
                if j["id"] not in seen:
                    seen.add(j["id"])
                    send_job(OWNER, j)
            for a in api("GET", "/api/references", cid=cid, params={"status": "candidate"}):
                if a["id"] not in state["refs"]:
                    state["refs"].add(a["id"])
                    send_candidate(OWNER, a)
            for a in api("GET", "/api/voice/candidates", cid=cid, params={"status": "candidate"}):
                if a["id"] not in state["voices"]:
                    state["voices"].add(a["id"])
                    send_voice_candidate(OWNER, a)
            evs = api("GET", "/api/events", cid=cid, params={"limit": 200})
            new = [e for e in evs if e["id"] > state["last_event"]]
            if state["last_event"] >= 0:  # ilk turda eski olayları tekrar gönderme
                for e in reversed(new):
                    if e["action"] == "publish_manual" and e["job_id"]:
                        send_manual(OWNER, e["job_id"], e["detail"])
                    elif e["action"] in NOTIFY_EVENTS:
                        say(OWNER, f"{tag}{NOTIFY_EVENTS[e['action']]}" + (f" #{e['job_id']}" if e["job_id"] else "")
                            + (f"\n{esc(e['detail'])}" if e["detail"] else ""))
            if evs:
                newest = max(newest, max(e["id"] for e in evs))
        state["last_event"] = max(newest, 0)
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
        {"command": "reklam", "description": "İçeriği reklam yap (/reklam no marka)"},
        {"command": "sponsor", "description": "Markalar, ürün fotoğrafları, kanıtlı iddialar"},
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
        {"command": "baglan", "description": "Instagram/Facebook/YouTube/TikTok bağla"},
        {"command": "yayin", "description": "Sıradaki ve son yayınlar"},
        {"command": "yayinla", "description": "Onaylı içeriği hemen yayınla (/yayinla no)"},
        {"command": "iptal", "description": "Yayın planını iptal et (/iptal no)"},
        {"command": "analiz", "description": "İstatistikler (/analiz rapor)"},
        {"command": "otopilot", "description": "Oto pilot durumu (/otopilot kapat|ac)"},
        {"command": "strateji", "description": "Haftanın stratejisi (/strateji yenile)"},
        {"command": "trend", "description": "Gündem (/trend konu ekler)"},
        {"command": "ogren", "description": "Sistemin öğrendikleri"},
        {"command": "kalite", "description": "Metni kalite kontrolden geçir (/kalite no)"},
        {"command": "dongu", "description": "Haftalık döngüyü şimdi çalıştır"},
        {"command": "karakter", "description": "Karakterler (/karakter yeni ...)"},
        {"command": "gelir", "description": "Gelir özeti / ekle (/gelir 1500 TL sponsor)"},
        {"command": "yedek", "description": "Veri yedeği (/yedek tam)"},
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
                weekly_backup(state)
                last_check = time.time()
        except Exception as e:
            print("hata:", e)
            time.sleep(5)


if __name__ == "__main__":
    main()
