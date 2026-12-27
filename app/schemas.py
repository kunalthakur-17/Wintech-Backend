# Data models (Pydantic) used to validate incoming requests and shape API responses.
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


# --- Student Applications ---

ApplicationStatus = str


class ApplicationCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    fathers_name: str = Field(..., min_length=2, max_length=120)
    gender: str = Field(..., min_length=1, max_length=40)
    phone: str = Field(..., min_length=7, max_length=20)
    email: Optional[str] = Field(default=None, max_length=160)
    address: str = Field(..., min_length=4, max_length=400)
    state: str = Field(..., min_length=2, max_length=80)
    country: str = Field(..., min_length=2, max_length=80)
    qualification: str = Field(..., min_length=1, max_length=100)
    applying_for: str = Field(default="All", min_length=1, max_length=100)

    @field_validator(
        "name",
        "fathers_name",
        "gender",
        "address",
        "state",
        "country",
        "phone",
        "qualification",
        "applying_for",
    )
    @classmethod
    def strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("This field cannot be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def clean_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned


class ApplicationStatusUpdate(BaseModel):
    status: str = Field(..., min_length=1, max_length=50)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("status")
    @classmethod
    def strip_status(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned:
            raise ValueError("Status cannot be blank.")
        return cleaned


class ApplicationOut(BaseModel):
    id: int
    name: str
    fathers_name: str
    gender: str
    phone: str
    email: Optional[str] = None
    address: str
    state: str
    country: str
    qualification: str
    applying_for: str
    status: ApplicationStatus
    notes: Optional[str] = None
    created_at: datetime


class ApplicationStats(BaseModel):
    total: int
    pending: int
    contacted: int
    enrolled: int
    archived: int


# --- Site Settings ---

class ReasonIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=120)
    detail: str = Field(..., min_length=4, max_length=500)
    sort_order: int = 0


class ReasonOut(ReasonIn):
    id: int


class InstituteSettingsUpdate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    tagline: str = Field(..., min_length=2, max_length=200)
    hero_headline: str = Field(..., min_length=4, max_length=160)
    hero_subtitle: str = Field(..., min_length=10, max_length=600)
    founded_year: int = Field(..., ge=1900, le=2100)
    founded_label: str = Field(..., min_length=2, max_length=60)
    founder: str = Field(..., min_length=2, max_length=120)
    founder_role: str = Field(..., min_length=2, max_length=120)
    city: str = Field(..., min_length=2, max_length=80)
    state: str = Field(..., min_length=2, max_length=80)
    country: str = Field(..., min_length=2, max_length=80)
    mission: str = Field(..., min_length=4, max_length=400)
    about_paragraphs: list[str] = Field(..., min_length=1)
    logo_url: Optional[str] = None
    hero_image_url: Optional[str] = None
    facebook_url: Optional[str] = ""
    intro_video_url: Optional[str] = ""
    prospectus_url: Optional[str] = ""
    prospectus_video_url: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    address: Optional[str] = ""
    timings: Optional[str] = ""


class InstituteInfoOut(InstituteSettingsUpdate):
    years_active: int
    reasons_to_join: list[ReasonOut]


# --- Services / Courses ---

class ServiceIn(BaseModel):
    slug: str = Field(..., min_length=2, max_length=100, pattern=r"^[a-z0-9-]+$")
    title: str = Field(..., min_length=2, max_length=120)
    short_description: str = Field(..., min_length=5, max_length=260)
    description: str = Field(..., min_length=10, max_length=2000)
    highlights: list[str] = Field(default_factory=list)
    image_url: Optional[str] = None
    icon: str = Field(default="mic", min_length=1, max_length=40)
    sort_order: int = 0


class ServiceOut(ServiceIn):
    id: int


# --- Demo Videos ---

class DemoVideoIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=180)
    platform: str = Field(..., min_length=1, max_length=40)
    url: str = Field(..., min_length=8, max_length=500)
    youtube_id: Optional[str] = Field(default=None, max_length=40)
    category: str = Field(..., min_length=1, max_length=60)
    sort_order: int = 0

    @field_validator("platform", "category")
    @classmethod
    def strip_demo_fields(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("This field cannot be blank.")
        return cleaned


class DemoVideoOut(DemoVideoIn):
    id: int


# --- Celebrations & Friends ---

class CelebrationLinkIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=180)
    kind: str = Field(..., min_length=1, max_length=60)
    year_label: Optional[str] = Field(default="", max_length=60)
    url: str = Field(..., min_length=8, max_length=500)
    sort_order: int = 0

    @field_validator("kind")
    @classmethod
    def strip_kind(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Type cannot be blank.")
        return cleaned


class CelebrationLinkOut(CelebrationLinkIn):
    id: int


class FriendIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    sort_order: int = 0


class FriendOut(FriendIn):
    id: int


class CelebrationsOut(BaseModel):
    functions: list[CelebrationLinkOut]
    awards: list[CelebrationLinkOut]
    items: list[CelebrationLinkOut] = Field(default_factory=list)
    friends: list[str]
    friend_items: list[FriendOut]


# --- Gallery Photos ---

class GalleryPhotoIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=140)
    caption: Optional[str] = Field(default="", max_length=260)
    image_url: str = Field(..., min_length=2, max_length=500)
    sort_order: int = 0


class GalleryPhotoOut(GalleryPhotoIn):
    id: int


# --- Media Uploads ---

class MediaUploadIn(BaseModel):
    filename: str = Field(..., min_length=1, max_length=160)
    data_base64: str = Field(..., min_length=16)
    title: Optional[str] = Field(default=None, max_length=140)
    caption: Optional[str] = Field(default="", max_length=260)
    add_to_gallery: bool = True


class MediaFileOut(BaseModel):
    filename: str
    url: str
    size_bytes: int
    modified_at: str
    used_in: list[str] = Field(default_factory=list)
    gallery_id: Optional[int] = None


class AdminSummaryOut(BaseModel):
    applications_total: int
    applications_pending: int
    services_count: int
    reasons_count: int
    demos_count: int
    celebrations_count: int
    friends_count: int
    media_count: int
    gallery_count: int = 0
