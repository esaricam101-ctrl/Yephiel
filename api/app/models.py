"""Veri modeli. Her kayıt character_id taşır: sistem birden çok karaktere
(ve BNOS'tan tamamen ayrı kalmaya) hazırdır."""
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class Character(Base):
    __tablename__ = "characters"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # ör. "yephiel"
    name: Mapped[str] = mapped_column(String(120))
    dna: Mapped[dict] = mapped_column(JSON, default=dict)  # character/*.yaml içeriği
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# İçerik işi durumları (sırasıyla):
# idea -> scripted -> (image_queued | video_queued) -> media_ready -> awaiting_approval -> approved
#   -> scheduled -> published
# yan yollar: rejected, failed.  image_queued: görsel ücretsiz GPU sırasında; video_queued: Shorts
# hazırlanıyor (sahne görselleri + ses + klipler + montaj, bkz. VideoPlan.stage)
JOB_STATUSES = (
    "idea", "scripted", "image_queued", "video_queued", "media_ready", "awaiting_approval",
    "approved", "scheduled", "published", "rejected", "failed",
)


class ContentJob(Base):
    __tablename__ = "content_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(ForeignKey("characters.id"), index=True)
    format: Mapped[str] = mapped_column(String(32))  # photo | carousel | short | story
    platforms: Mapped[list] = mapped_column(JSON, default=list)  # ["instagram", "tiktok", ...]
    status: Mapped[str] = mapped_column(String(32), default="idea", index=True)
    topic: Mapped[str] = mapped_column(Text, default="")
    script: Mapped[str] = mapped_column(Text, default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    sponsor: Mapped[str] = mapped_column(String(120), default="")  # reklam veren marka; boş = reklam değil
    face_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(ForeignKey("characters.id"), index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("content_jobs.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32))  # image | video | audio | reference
    url: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EventLog(Base):
    """Her adımın kaydı: kim, ne yaptı. Panelde ve Telegram'da geçmiş olarak görünür."""
    __tablename__ = "event_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(32))  # panel | telegram | n8n | system
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CostEntry(Base):
    """Her ücretli/ücretsiz çağrının maliyet kaydı. Aylık sınır buradan hesaplanır."""
    __tablename__ = "cost_ledger"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(64))
    usd: Mapped[float] = mapped_column(Float, default=0.0)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CharacterState(Base):
    """Karaktere ait değişen ayarlar: eğitilmiş LoRA adresi, eğitim işi, yüz eşiği vb.
    (anahtar/değer). DNA dosyası sabit kuralları tutar, burası sistemin öğrendiklerini."""
    __tablename__ = "character_state"
    character_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class VideoPlan(Base):
    """Bir Shorts videosunun yapım planı ve ilerleyişi (Faz 3).

    stage: assets (sahne görselleri + ses ücretsiz GPU'da) -> clips (hareketli klipler) ->
           animate (yedek: klipler Kaggle'da) -> montage (FFmpeg) -> done | failed
    scenes: [{"say": Türkçe cümle, "visual": İngilizce sahne, "motion": bool, "motion_prompt": str,
              "image": /media/..., "face_score": float, "audio": /media/..., "duration": sn,
              "voice_score": float, "clip": /media/..., "clip_status": ...}]
    """
    __tablename__ = "video_plans"
    job_id: Mapped[int] = mapped_column(ForeignKey("content_jobs.id"), primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    stage: Mapped[str] = mapped_column(String(32), default="assets", index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    scenes: Mapped[list] = mapped_column(JSON, default=list)
    info: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


# ---------- sponsorlar ----------
class Sponsor(Base):
    """Reklam veren markanın kartı. ContentJob.sponsor ile adından (name_key) eşleşir."""
    __tablename__ = "sponsors"
    __table_args__ = (UniqueConstraint("character_id", "name_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(120))
    name_key: Mapped[str] = mapped_column(String(160))
    proven_claims: Mapped[list] = mapped_column(JSON, default=list)  # kanıtını gördüğün etki iddiaları
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SponsorPhoto(Base):
    """Markanın gönderdiği gerçek ürün fotoğrafı. label: ürünün adı; içerikte geçerse bu fotoğraf kullanılır."""
    __tablename__ = "sponsor_photos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    sponsor_id: Mapped[int] = mapped_column(ForeignKey("sponsors.id"), index=True)
    label: Mapped[str] = mapped_column(String(80), default="")
    url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------- Faz 4: yayın ve analitik ----------
class Account(Base):
    """Bağlı platform hesabı. provider: meta (Instagram + Facebook sayfası) | youtube | tiktok.
    Anahtarlar sadece sunucudaki veritabanında durur; panelde/bot'ta asla gösterilmez."""
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("character_id", "provider"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(Text, default="")  # ör. "@yephiel · Yephiel sayfası"
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # anahtarlar, sayfa/hesap numaraları
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


# Yayın durumları: queued -> processing -> published | private (YouTube denetim öncesi) |
#   inbox (TikTok uygulamasına taslak olarak gitti) | manual (hesap bağlı değil, dosya sana geldi)
#   yan yollar: failed (3 deneme olmadı), cancelled (sen iptal ettin)
POST_STATUSES = ("queued", "processing", "published", "private", "inbox", "manual", "failed", "cancelled")
POST_DONE = ("published", "private", "inbox", "manual", "failed", "cancelled")


class Post(Base):
    """Bir içeriğin bir platformdaki yayını."""
    __tablename__ = "posts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("content_jobs.id"), index=True)
    platform: Mapped[str] = mapped_column(String(32))  # instagram | facebook | youtube | tiktok
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    external_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    url: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[dict] = mapped_column(JSON, default=dict)  # ara adımlar (kapsayıcı no, yükleme no)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Metric(Base):
    """İstatistik ölçümü (zaman içinde birikir). kind: post (bir gönderi) | account (hesabın tamamı)."""
    __tablename__ = "metrics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="post")
    post_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    external_id: Mapped[str] = mapped_column(String(128), default="")
    views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reach: Mapped[int | None] = mapped_column(Integer, nullable=True)
    likes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comments: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shares: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saves: Mapped[int | None] = mapped_column(Integer, nullable=True)
    followers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


# ---------- Faz 5: tam otomasyon ve öğrenme ----------
class QualityReview(Base):
    """Kalite kontrol ajanının bir içerik metni hakkındaki kararı (her deneme ayrı satır)."""
    __tablename__ = "quality_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    job_id: Mapped[int] = mapped_column(Integer, index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    ok: Mapped[bool] = mapped_column(default=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0-10
    issues: Mapped[list] = mapped_column(JSON, default=list)
    provider: Mapped[str] = mapped_column(String(64), default="")  # "kurallar" = yapay zekâsız kontrol
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------- Faz 6: ölçekleme ----------
class Revenue(Base):
    """Gelir kaydı (sponsorluk, ortaklık, platform ödemesi...). Döviz çevrilmez: her para birimi ayrı toplanır."""
    __tablename__ = "revenue"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    character_id: Mapped[str] = mapped_column(String(64), index=True)
    amount: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(8), default="TRY")
    source: Mapped[str] = mapped_column(String(32), default="diger")  # sponsor | ortaklik | platform | urun | diger
    note: Mapped[str] = mapped_column(Text, default="")
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
