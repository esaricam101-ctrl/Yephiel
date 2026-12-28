"""Her platformun resmi yayın API'si. Her çağrı yayını bir adım ilerletir (sunucu her dakika çağırır).

instagram : Instagram Graph API (Facebook girişiyle, sayfa anahtarı). Kapsayıcı oluştur -> hazır olunca yayınla.
facebook  : Sayfa fotoğrafı (/photos) veya Reels (/video_reels: başlat -> dosyayı Meta kendisi indirir -> yayınla).
youtube   : YouTube Data API v3 videos.insert (sürdürülebilir yükleme). Denetim öncesi zorunlu "private".
tiktok    : Content Posting API. inbox: taslak olarak TikTok uygulamana gelir; direct: doğrudan yayın.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from .. import models
from ..config import settings
from . import accounts, http
from .accounts import TIKTOK_API, graph
from .http import PublishError, RetryLater

PROCESS_TIMEOUT = 60 * 60  # bir platform dosyayı 1 saatte işlemezse hata say


@dataclass
class Media:
    kind: str     # image | video
    url: str      # herkese açık adres (platform buradan indirir)
    path: Path    # sunucudaki dosya (yüklemeli platformlar için)
    caption: str
    title: str
    sponsored: bool = False  # reklam: platformun "ücretli ortaklık" işareti de açılır


def _started(post: models.Post) -> float:
    return float((post.state or {}).get("started", time.time()))


def _set_state(post: models.Post, **kw) -> None:
    post.state = {**(post.state or {}), **kw}


def _timeout(post: models.Post, what: str) -> None:
    if time.time() - _started(post) > PROCESS_TIMEOUT:
        raise RetryLater(f"{what} 1 saatte hazır olmadı")


# ---------- Instagram ----------
def instagram(acc: models.Account, post: models.Post, m: Media) -> str:
    d = acc.data or {}
    ig, token = d.get("ig_id"), d.get("page_token")
    if not ig:
        raise PublishError("Facebook sayfana bağlı bir Instagram profesyonel hesabı yok (docs/FAZ4.md, adım 1)")
    st = post.state or {}
    with http.client() as c:
        if not st.get("container"):
            body = {"caption": m.caption, "access_token": token, "is_ai_generated": "true"}
            if m.sponsored:
                body["is_paid_partnership"] = "true"
            if m.kind == "video":
                body.update(media_type="REELS", video_url=m.url, share_to_feed="true")
            else:
                body.update(image_url=m.url)
            r = http.meta_json(c.post(graph(f"{ig}/media"), data=body))
            _set_state(post, container=r["id"], started=time.time())
            return "processing"
        s = http.meta_json(c.get(graph(st["container"]), params={"fields": "status_code,status",
                                                                  "access_token": token}))
        code = s.get("status_code")
        if code in ("ERROR", "EXPIRED"):
            _set_state(post, container="")  # sonraki denemede yeni kapsayıcı
            raise RetryLater(f"Instagram dosyayı işleyemedi: {s.get('status', code)}")
        if code != "FINISHED":
            _timeout(post, "Instagram videosu")
            return "processing"
        r = http.meta_json(c.post(graph(f"{ig}/media_publish"), data={"creation_id": st["container"],
                                                                      "access_token": token}))
        post.external_id = r["id"]
        try:
            link = http.meta_json(c.get(graph(r["id"]), params={"fields": "permalink", "access_token": token}))
            post.url = link.get("permalink", "")
        except (PublishError, RetryLater):
            post.url = ""
    return "published"


# ---------- Facebook sayfası ----------
def facebook(acc: models.Account, post: models.Post, m: Media) -> str:
    d = acc.data or {}
    page, token = d["page_id"], d["page_token"]
    st = post.state or {}
    with http.client() as c:
        if m.kind == "image":
            r = http.meta_json(c.post(graph(f"{page}/photos"), data={
                "url": m.url, "caption": m.caption, "published": "true", "access_token": token}))
            post.external_id = r.get("post_id") or r["id"]
            post.url = f"https://www.facebook.com/{post.external_id}"
            return "published"
        if not st.get("video_id"):
            r = http.meta_json(c.post(graph(f"{page}/video_reels"), data={"upload_phase": "start",
                                                                          "access_token": token}))
            vid = r["video_id"]
            up = c.post(f"https://rupload.facebook.com/video-upload/{settings.graph_version}/{vid}",
                        headers={"Authorization": f"OAuth {token}", "file_url": m.url})
            if not http.meta_json(up).get("success"):
                raise RetryLater("Facebook videoyu indiremedi")
            http.meta_json(c.post(graph(f"{page}/video_reels"), data={
                "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
                "description": m.caption, "title": m.title, "access_token": token}))
            _set_state(post, video_id=vid, started=time.time())
            post.external_id = vid
            return "processing"
        s = http.meta_json(c.get(graph(st["video_id"]), params={"fields": "status,permalink_url",
                                                                "access_token": token}))
        vs = (s.get("status") or {}).get("video_status", "")
        if vs == "error":
            _set_state(post, video_id="")
            raise RetryLater("Facebook videoyu işleyemedi")
        if vs not in ("ready", "published"):
            _timeout(post, "Facebook videosu")
            return "processing"
        link = s.get("permalink_url") or f"/reel/{st['video_id']}"
        post.url = link if link.startswith("http") else f"https://www.facebook.com{link}"
    return "published"


# ---------- YouTube ----------
def youtube(acc: models.Account, post: models.Post, m: Media) -> str:
    if m.kind != "video":
        raise PublishError("YouTube'a sadece video gönderilir")
    token = accounts.youtube_token(acc)
    title = (m.title or m.caption.split("\n")[0])[:85].strip()
    if "#shorts" not in title.lower():
        title = f"{title} #Shorts"
    privacy = settings.youtube_privacy if settings.youtube_privacy in ("private", "unlisted", "public") \
        else "private"
    meta = {"snippet": {"title": title[:100], "description": m.caption[:4900], "categoryId": "22",
                        "defaultLanguage": "tr", "defaultAudioLanguage": "tr"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True}}
    if m.sponsored:
        meta["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
    data = m.path.read_bytes()
    with http.client(timeout=600) as c:
        init = c.post("https://www.googleapis.com/upload/youtube/v3/videos",
                      params={"uploadType": "resumable", "part": ",".join(meta)}, json=meta,
                      headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/mp4",
                               "X-Upload-Content-Length": str(len(data))})
        http.google_json(init)
        loc = init.headers.get("location")
        if not loc:
            raise RetryLater("YouTube yükleme adresi vermedi")
        r = http.google_json(c.put(loc, content=data, headers={"Content-Type": "video/mp4"}))
    post.external_id = r["id"]
    post.url = f"https://youtube.com/shorts/{r['id']}"
    got = (r.get("status") or {}).get("privacyStatus", privacy)
    return "published" if got == "public" else "private"


# ---------- TikTok ----------
CHUNK = 10 * 1024 * 1024


def _chunks(size: int) -> tuple[int, int]:
    """TikTok kuralı: 64 MB'a kadar tek parça; üstü 10 MB'lık parçalar, artan son parçaya eklenir."""
    if size <= 64 * 1024 * 1024:
        return size, 1
    return CHUNK, size // CHUNK


def tiktok(acc: models.Account, post: models.Post, m: Media) -> str:
    if m.kind != "video":
        raise PublishError("TikTok'a sadece video gönderilir")
    token = accounts.tiktok_token(acc)
    H = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    st = post.state or {}
    with http.client(timeout=600) as c:
        if not st.get("publish_id"):
            data = m.path.read_bytes()
            size = len(data)
            chunk, count = _chunks(size)
            body: dict = {"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk,
                                          "total_chunk_count": count}}
            if settings.tiktok_mode == "direct":
                ci = http.tiktok_json(c.post(f"{TIKTOK_API}/v2/post/publish/creator_info/query/", headers=H))
                opts = (ci.get("data") or {}).get("privacy_level_options") or ["SELF_ONLY"]
                privacy = "PUBLIC_TO_EVERYONE" if "PUBLIC_TO_EVERYONE" in opts else opts[-1]
                body["post_info"] = {"title": m.caption[:2200], "privacy_level": privacy, "is_aigc": True,
                                     # gizli gönderi "ücretli ortaklık" olamaz (TikTok kuralı)
                                     "brand_content_toggle": m.sponsored and privacy == "PUBLIC_TO_EVERYONE",
                                     "brand_organic_toggle": False}
                url = f"{TIKTOK_API}/v2/post/publish/video/init/"
                _set_state(post, privacy=privacy)
            else:
                url = f"{TIKTOK_API}/v2/post/publish/inbox/video/init/"
            r = http.tiktok_json(c.post(url, headers=H, json=body))["data"]
            for i in range(count):
                start = i * chunk
                end = size if i == count - 1 else start + chunk
                up = c.put(r["upload_url"], content=data[start:end], headers={
                    "Content-Type": "video/mp4", "Content-Length": str(end - start),
                    "Content-Range": f"bytes {start}-{end - 1}/{size}"})
                if up.status_code >= 400:
                    raise RetryLater(f"TikTok yükleme parçası olmadı ({up.status_code})")
            _set_state(post, publish_id=r["publish_id"], started=time.time(), caption_head=m.caption[:60])
            return "processing"
        s = http.tiktok_json(c.post(f"{TIKTOK_API}/v2/post/publish/status/fetch/", headers=H,
                                    json={"publish_id": st["publish_id"]}))["data"]
    status = s.get("status", "")
    if status == "FAILED":
        _set_state(post, publish_id="")
        raise RetryLater(f"TikTok: {s.get('fail_reason', 'olmadı')}")
    if status == "SEND_TO_USER_INBOX":
        return "inbox"
    if status == "PUBLISH_COMPLETE":
        ids = s.get("publicaly_available_post_id") or s.get("publicly_available_post_id") or []
        if ids:
            post.external_id = str(ids[0])
            user = (acc.data or {}).get("username", "")
            post.url = f"https://www.tiktok.com/@{user}/video/{ids[0]}" if user else ""
        if settings.tiktok_mode != "direct":
            return "published"
        return "published" if (post.state or {}).get("privacy") == "PUBLIC_TO_EVERYONE" else "private"
    _timeout(post, "TikTok videosu")
    return "processing"


STEPS = {"instagram": instagram, "facebook": facebook, "youtube": youtube, "tiktok": tiktok}
