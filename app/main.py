import csv
import io
import json
import os
import re
import zipfile
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from pydantic import ValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware
from pypdf.errors import PdfReadError

from app.database import SessionLocal, get_db, initialize_database
from app.engine import assess_realism, extract_skills, make_roadmap, normalize_skill, score_match
from app.models import Application, ChatMessage, Opportunity, StudentProfile, User, utc_now
from app.schemas import (
    ApplicationUpdate,
    AssistantPrompt,
    Credentials,
    OpportunityCreate,
    OpportunityPatch,
    ProfileUpdate,
    AccountStatus,
)
from app.security import (
    LoginRateLimiter,
    admin_user,
    current_user,
    hash_password,
    login_limiter,
    require_csrf,
    session_secret,
    verify_password,
)

MAX_RESUME_BYTES = 5 * 1024 * 1024
APP_DIR = Path(__file__).resolve().parent
resume_limiter = LoginRateLimiter(limit=5, window_seconds=3600)
assistant_limiter = LoginRateLimiter(limit=20, window_seconds=3600)


def published_listing_filters():
    return (
        Opportunity.status == "published",
        Opportunity.verified.is_(True),
        or_(Opportunity.deadline == "", Opportunity.deadline >= date.today().isoformat()),
    )


def opportunity_dict(item: Opportunity) -> dict[str, Any]:
    result = {
        key: getattr(item, key)
        for key in (
            "id", "title", "company", "description", "required_skills", "required_education",
            "experience_months", "location", "state", "work_mode", "category", "opportunity_type",
            "paid", "stipend_min", "stipend_max", "duration_months", "application_url",
            "source_name", "source_url", "verified", "status", "deadline",
        )
    }
    result["created_at"] = item.created_at.isoformat() if item.created_at else None
    result["verified_at"] = item.verified_at.isoformat() if item.verified_at else None
    result["realism"] = assess_realism(result)
    return result


def profile_dict(profile: StudentProfile) -> dict[str, Any]:
    return {
        "full_name": profile.full_name,
        "education": profile.education or [],
        "skills": profile.skills or [],
        "projects": profile.projects or [],
        "experience_details": profile.experience_details or [],
        "certifications": profile.certifications or [],
        "experience_months": profile.experience_months,
        "interests": profile.interests or [],
        "locations": profile.locations or [],
        "work_modes": profile.work_modes or [],
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }


def score_for(profile: StudentProfile | None, item: Opportunity) -> dict[str, Any] | None:
    if profile is None:
        return None
    return score_match(profile_dict(profile), opportunity_dict(item))


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        app_env = os.getenv("APP_ENV", "development").lower()
        if app_env in {"development", "test"}:
            initialize_database()
        admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
        admin_password = os.getenv("ADMIN_PASSWORD", "")
        production = app_env == "production"
        if production and (bool(admin_email) != bool(admin_password)):
            raise RuntimeError("ADMIN_EMAIL and ADMIN_PASSWORD must be configured together.")
        if production and admin_password and len(admin_password) < 16:
            raise RuntimeError("ADMIN_PASSWORD must contain at least 16 characters.")
        if admin_email and admin_password:
            with SessionLocal() as db:
                admin = db.scalar(select(User).where(User.email == admin_email))
                if admin is None:
                    db.add(User(email=admin_email, password_hash=hash_password(admin_password), role="admin"))
                    db.commit()
        yield

    application = FastAPI(
        title="AI Internship Finder",
        description="Explainable internship matching and skill-gap analysis for early-career talent.",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        SessionMiddleware,
        secret_key=session_secret(),
        session_cookie="aif_session",
        max_age=60 * 60 * 24 * 7,
        same_site="strict",
        https_only=os.getenv("APP_ENV", "development").lower() == "production",
    )

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
            "img-src 'self' data:; font-src 'self' https://fonts.gstatic.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; script-src 'self'; "
            "connect-src 'self'"
        )
        if os.getenv("APP_ENV", "development").lower() == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    @application.get("/api/health")
    def health():
        return {"status": "ok"}

    @application.get("/api/csrf")
    def csrf_token(request: Request):
        import secrets

        token = request.session.get("csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            request.session["csrf_token"] = token
        return {"csrf_token": token}

    @application.post("/api/auth/register", status_code=201, dependencies=[Depends(require_csrf)])
    def register(payload: Credentials, request: Request, db: Session = Depends(get_db)):
        login_limiter.check(request.client.host if request.client else "unknown")
        if db.scalar(select(User).where(User.email == payload.email)):
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        user = User(email=payload.email, password_hash=hash_password(payload.password))
        db.add(user)
        db.flush()
        db.add(StudentProfile(user_id=user.id))
        db.commit()
        request.session.clear()
        request.session.update({"user_id": user.id, "csrf_token": __import__("secrets").token_urlsafe(32)})
        return {"id": user.id, "email": user.email, "role": user.role}

    @application.post("/api/auth/login", dependencies=[Depends(require_csrf)])
    def login(payload: Credentials, request: Request, db: Session = Depends(get_db)):
        login_limiter.check(request.client.host if request.client else "unknown")
        user = db.scalar(select(User).where(User.email == payload.email))
        if user is None or not user.active or not verify_password(payload.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Email or password is incorrect.")
        request.session.clear()
        request.session.update({"user_id": user.id, "csrf_token": __import__("secrets").token_urlsafe(32)})
        return {"id": user.id, "email": user.email, "role": user.role}

    @application.post("/api/auth/logout", dependencies=[Depends(require_csrf)])
    def logout(request: Request):
        request.session.clear()
        return {"ok": True}

    @application.get("/api/me")
    def me(request: Request, db: Session = Depends(get_db)):
        user_id = request.session.get("user_id")
        if not user_id:
            return {"authenticated": False}
        account = db.get(User, user_id)
        if account is None or not account.active:
            csrf_token = request.session.get("csrf_token")
            request.session.clear()
            if csrf_token:
                request.session["csrf_token"] = csrf_token
            return {"authenticated": False}
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == account.id))
        return {
            "authenticated": True,
            "id": account.id,
            "email": account.email,
            "role": account.role,
            "profile": profile_dict(profile) if profile else None,
        }

    @application.get("/api/stats")
    def stats(db: Session = Depends(get_db)):
        return {
            "opportunities": db.scalar(select(func.count()).select_from(Opportunity).where(*published_listing_filters())) or 0,
            "companies": db.scalar(select(func.count(func.distinct(Opportunity.company))).where(*published_listing_filters())) or 0,
            "domains": db.scalar(select(func.count(func.distinct(Opportunity.category))).where(*published_listing_filters())) or 0,
        }

    @application.get("/api/profile")
    def get_profile(user=Depends(current_user), db: Session = Depends(get_db)):
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user["id"]))
        if profile is None:
            raise HTTPException(status_code=404, detail="Profile not found.")
        return profile_dict(profile)

    @application.put("/api/profile", dependencies=[Depends(require_csrf)])
    def update_profile(
        payload: ProfileUpdate,
        user=Depends(current_user),
        db: Session = Depends(get_db),
    ):
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user["id"]))
        if profile is None:
            profile = StudentProfile(user_id=user["id"])
            db.add(profile)
        for key, value in payload.model_dump(exclude_unset=True).items():
            if value is not None:
                if key == "skills":
                    normalized = []
                    for item in value:
                        if isinstance(item, dict) and str(item.get("name", "")).strip():
                            normalized.append({
                                "name": normalize_skill(str(item["name"])),
                                "level": str(item.get("level", "Beginner")).title(),
                            })
                        elif isinstance(item, str) and item.strip():
                            normalized.append({"name": normalize_skill(item), "level": "Beginner"})
                    value = normalized
                setattr(profile, key, value)
        profile.updated_at = utc_now()
        db.commit()
        db.refresh(profile)
        return profile_dict(profile)

    @application.delete("/api/account", status_code=204, dependencies=[Depends(require_csrf)])
    def delete_account(request: Request, user=Depends(current_user), db: Session = Depends(get_db)):
        db.query(ChatMessage).filter(ChatMessage.user_id == user["id"]).delete(synchronize_session=False)
        db.query(Application).filter(Application.user_id == user["id"]).delete(synchronize_session=False)
        db.query(StudentProfile).filter(StudentProfile.user_id == user["id"]).delete(synchronize_session=False)
        db.query(User).filter(User.id == user["id"]).delete(synchronize_session=False)
        db.commit()
        request.session.clear()

    @application.post("/api/resume", dependencies=[Depends(require_csrf)])
    async def upload_resume(
        file: UploadFile = File(...),
        user=Depends(current_user),
        db: Session = Depends(get_db),
    ):
        resume_limiter.check(str(user["id"]))
        filename = (file.filename or "").lower()
        if not filename.endswith((".pdf", ".docx")):
            raise HTTPException(status_code=415, detail="Upload a PDF or DOCX resume.")
        raw = await file.read(MAX_RESUME_BYTES + 1)
        await file.close()
        if len(raw) > MAX_RESUME_BYTES:
            raise HTTPException(status_code=413, detail="Resume must be 5 MB or smaller.")
        try:
            if filename.endswith(".pdf"):
                if not raw.startswith(b"%PDF-"):
                    raise ValueError("The file is not a readable PDF.")
                from pypdf import PdfReader

                pages = PdfReader(io.BytesIO(raw)).pages
                if len(pages) > 30:
                    raise ValueError("Resume has more than 30 pages.")
                text = "\n".join(page.extract_text() or "" for page in pages)
            else:
                if not raw.startswith(b"PK"):
                    raise ValueError("The file is not a readable DOCX document.")
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    if len(archive.infolist()) > 5000 or sum(part.file_size for part in archive.infolist()) > 25 * 1024 * 1024:
                        raise ValueError("The document expands beyond the supported size.")
                text = "\n".join(paragraph.text for paragraph in Document(io.BytesIO(raw)).paragraphs)
        except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile, PdfReadError, PackageNotFoundError) as exc:
            raise HTTPException(status_code=400, detail="We could not read this resume. Try exporting it as a text-based PDF or DOCX.") from exc
        text = re.sub(r"[ \t]+", " ", text).strip()
        if len(text) < 40:
            raise HTTPException(status_code=400, detail="The resume contains too little readable text to analyze.")
        found_skills = extract_skills(text)
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user["id"]))
        if profile is None:
            profile = StudentProfile(user_id=user["id"])
            db.add(profile)
        current = {item.get("name", ""): item for item in profile.skills or [] if isinstance(item, dict)}
        profile.skills = [
            {"name": skill, "level": current.get(skill, {}).get("level", "Beginner")}
            for skill in sorted(set(found_skills) | set(current))
        ]
        profile.resume_text = text
        lines = [line.strip(" •-\t") for line in text.splitlines() if line.strip()]
        education_lines = [
            line for line in lines
            if re.search(r"\b(b\.?tech|b\.?e\.|bachelor|diploma|polytechnic|b\.?sc|m\.?tech|master|class 12|class xii|cgpa)\b", line, re.I)
        ]
        project_lines = []
        in_projects = False
        experience_lines = []
        in_experience = False
        for line in lines:
            if re.fullmatch(r"(work )?experience|employment history", line, re.I):
                in_experience = True
                in_projects = False
                continue
            if in_experience and re.fullmatch(r"(education|skills|projects?|certifications?|awards?)", line, re.I):
                in_experience = False
            if in_experience:
                experience_lines.append(line[:300])
            if re.search(r"\b(projects?|portfolio)\b", line, re.I):
                in_projects = True
                in_experience = False
                continue
            if in_projects and re.search(r"\b(education|experience|skills|certifications?)\b", line, re.I):
                break
            if in_projects:
                project_lines.append(line[:300])
        if education_lines:
            profile.education = list(dict.fromkeys([*(profile.education or []), *education_lines[:8]]))
        if project_lines:
            profile.projects = list(dict.fromkeys([*(profile.projects or []), *project_lines[:8]]))
        if experience_lines:
            profile.experience_details = list(dict.fromkeys([*(profile.experience_details or []), *experience_lines[:8]]))
        certification_lines = [
            line for line in lines
            if re.search(r"\b(certification|certified|certificate|course completion)\b", line, re.I)
        ]
        if certification_lines:
            profile.certifications = list(dict.fromkeys([*(profile.certifications or []), *certification_lines[:8]]))
        confidence = min(98, 40 + (15 if found_skills else 0) + (15 if education_lines else 0) + (15 if project_lines else 0) + (10 if experience_lines else 0) + (5 if certification_lines else 0))
        db.commit()
        return {
            "filename": file.filename,
            "skills": profile.skills,
            "education": education_lines[:8],
            "projects": project_lines[:8],
            "experience": experience_lines[:8],
            "certifications": certification_lines[:8],
            "strengths": [f"Resume evidence mentions {skill}." for skill in found_skills[:5]],
            "missing_skills": [],
            "suggestions": ["Check the extracted details and edit anything that needs correction.", "Add measurable outcomes to project descriptions where you can support them with evidence."],
            "confidence": confidence,
            "text_characters": len(text),
        }

    @application.get("/api/opportunities")
    def list_opportunities(
        request: Request,
        q: str = Query(default="", max_length=160),
        location: str = Query(default="", max_length=120),
        state: str = Query(default="", max_length=100),
        category: str = Query(default="", max_length=80),
        opportunity_type: str = Query(default="", max_length=40),
        work_mode: str = Query(default="", max_length=20),
        paid: bool | None = None,
        min_stipend: int = Query(default=0, ge=0, le=10000000),
        max_duration_months: int = Query(default=0, ge=0, le=60),
        max_experience_months: int = Query(default=0, ge=0, le=600),
        required_education: str = Query(default="", max_length=240),
        limit: int = Query(default=30, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        db: Session = Depends(get_db),
    ):
        query = select(Opportunity).where(*published_listing_filters())
        if q.strip():
            term = f"%{q.strip()}%"
            query = query.where((Opportunity.title.ilike(term)) | (Opportunity.company.ilike(term)) | (Opportunity.description.ilike(term)))
        if location.strip():
            term = f"%{location.strip()}%"
            query = query.where((Opportunity.location.ilike(term)) | (Opportunity.state.ilike(term)))
        if category.strip():
            query = query.where(Opportunity.category.ilike(f"%{category.strip()}%"))
        if state.strip():
            query = query.where(Opportunity.state.ilike(f"%{state.strip()}%"))
        if opportunity_type.strip():
            query = query.where(Opportunity.opportunity_type == opportunity_type)
        if work_mode.strip():
            query = query.where(Opportunity.work_mode == work_mode)
        if paid is not None:
            query = query.where(Opportunity.paid.is_(paid))
        if min_stipend > 0:
            query = query.where(Opportunity.stipend_max >= min_stipend)
        if max_duration_months > 0:
            query = query.where(Opportunity.duration_months <= max_duration_months)
        if max_experience_months > 0:
            query = query.where(Opportunity.experience_months <= max_experience_months)
        if required_education.strip():
            query = query.where(Opportunity.required_education.ilike(f"%{required_education.strip()}%"))
        query = query.order_by(Opportunity.created_at.desc()).offset(offset).limit(limit)
        items = db.scalars(query).all()
        user_id = request.session.get("user_id")
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user_id)) if user_id else None
        return {"items": [{**opportunity_dict(item), "match": score_for(profile, item)} for item in items], "offset": offset, "limit": limit}

    @application.get("/api/opportunities/{opportunity_id}")
    def opportunity_detail(opportunity_id: int, request: Request, db: Session = Depends(get_db)):
        item = db.get(Opportunity, opportunity_id)
        if item is None or item.status != "published" or not item.verified or (item.deadline and item.deadline < date.today().isoformat()):
            raise HTTPException(status_code=404, detail="Opportunity not found.")
        user_id = request.session.get("user_id")
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user_id)) if user_id else None
        return {**opportunity_dict(item), "match": score_for(profile, item)}

    @application.get("/api/matches")
    def matches(user=Depends(current_user), db: Session = Depends(get_db)):
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user["id"]))
        if profile is None or not profile.skills:
            return {"items": [], "message": "Add skills or upload a resume to calculate your matches."}
        opportunities = db.scalars(select(Opportunity).where(*published_listing_filters())).all()
        ranked = []
        for item in opportunities:
            realism = assess_realism(opportunity_dict(item))
            match = score_match(profile_dict(profile), opportunity_dict(item))
            if realism["score"] >= 50 and match["score"] is not None and match["score"] >= 60:
                ranked.append({**opportunity_dict(item), "match": match})
        ranked.sort(key=lambda row: row["match"]["rank_score"], reverse=True)
        return {
            "items": ranked[:50],
            "message": "" if ranked else "No verified opportunity currently meets the 60% readiness threshold for this profile. Add evidence to your profile or check again when new listings are reviewed.",
        }

    @application.get("/api/roadmap")
    def roadmap(user=Depends(current_user), db: Session = Depends(get_db)):
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user["id"]))
        if not profile or not profile.skills:
            return {"duration_days": 30, "daily_hours": 2, "skills_covered": [], "weekly_plan": [], "message": "Add profile skills to get a gap-based roadmap."}
        matches_data = matches(user, db)
        if not matches_data["items"]:
            return {"duration_days": 30, "daily_hours": 2, "skills_covered": [], "weekly_plan": [], "message": "There are no verified opportunities at the 60% readiness threshold yet, so there are no role-specific skill gaps to plan around."}
        gaps = []
        for item in matches_data["items"][:10]:
            gaps.extend(item["match"]["missing_skills"])
        ranked_gaps = [skill for skill, _ in sorted(Counter(gaps).items(), key=lambda pair: pair[1], reverse=True)]
        return make_roadmap(ranked_gaps)

    @application.post("/api/applications", dependencies=[Depends(require_csrf)])
    def update_application(payload: ApplicationUpdate, user=Depends(current_user), db: Session = Depends(get_db)):
        item = db.get(Opportunity, payload.opportunity_id)
        if item is None or item.status != "published" or not item.verified or (item.deadline and item.deadline < date.today().isoformat()):
            raise HTTPException(status_code=404, detail="Opportunity not found.")
        application_record = db.scalar(
            select(Application).where(Application.user_id == user["id"], Application.opportunity_id == item.id)
        )
        if application_record is None:
            application_record = Application(user_id=user["id"], opportunity_id=item.id, status=payload.status)
            db.add(application_record)
        else:
            application_record.status = payload.status
        application_record.updated_at = utc_now()
        db.commit()
        return {"id": application_record.id, "opportunity_id": item.id, "status": application_record.status}

    @application.get("/api/applications")
    def list_applications(user=Depends(current_user), db: Session = Depends(get_db)):
        rows = db.execute(
            select(Application, Opportunity)
            .join(Opportunity, Application.opportunity_id == Opportunity.id)
            .where(Application.user_id == user["id"])
            .order_by(Application.updated_at.desc())
        ).all()
        return {"items": [{**opportunity_dict(item), "application_status": record.status, "updated_at": record.updated_at.isoformat()} for record, item in rows]}

    @application.get("/api/assistant/history")
    def assistant_history(user=Depends(current_user), db: Session = Depends(get_db)):
        messages = db.scalars(
            select(ChatMessage).where(ChatMessage.user_id == user["id"]).order_by(ChatMessage.created_at.asc()).limit(100)
        ).all()
        return {"items": [{"role": message.role, "content": message.content, "created_at": message.created_at.isoformat()} for message in messages]}

    @application.post("/api/assistant", dependencies=[Depends(require_csrf)])
    async def assistant(payload: AssistantPrompt, user=Depends(current_user), db: Session = Depends(get_db)):
        assistant_limiter.check(str(user["id"]))
        db.add(ChatMessage(user_id=user["id"], role="user", content=payload.message.strip()))
        db.commit()
        history = db.scalars(
            select(ChatMessage).where(ChatMessage.user_id == user["id"]).order_by(ChatMessage.created_at.desc()).limit(12)
        ).all()
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user["id"]))
        evidence = profile_dict(profile) if profile else {}
        for personal_field in ("full_name", "locations", "updated_at"):
            evidence.pop(personal_field, None)
        matched_jobs = matches(user, db)["items"][:5] if profile and profile.skills else []
        system_prompt = (
            "You are the AI Internship Finder career coach for Indian students and fresh graduates. "
            "Be specific, supportive, and transparent. Only state candidate facts present in this JSON evidence; "
            "do not invent experience, qualifications, job listings, deadlines, or guarantees. "
            "If evidence is missing, say what the student should add or verify. Explain matching as skill readiness, not a hiring probability. "
            f"Candidate profile and verified opportunities: {json.dumps({'profile': evidence, 'matches': [{'title': j['title'], 'company': j['company'], 'score': j['match']['score'], 'gaps': j['match']['missing_skills']} for j in matched_jobs]})}"
        )
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if api_key and payload.consent_external_ai:
            model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            messages = [{"role": "system", "content": system_prompt}]
            messages.extend({"role": message.role, "content": message.content} for message in reversed(history))
            try:
                async with httpx.AsyncClient(timeout=25) as client:
                    response = await client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={"model": model, "messages": messages, "temperature": 0.4},
                    )
                    response.raise_for_status()
                    answer = response.json()["choices"][0]["message"]["content"].strip()
            except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
                raise HTTPException(status_code=502, detail="The career assistant could not reach the configured AI service. Try again shortly.") from exc
            mode = "llm"
        else:
            answer = local_assistant_reply(payload.message, profile, matched_jobs)
            mode = "guided"
        db.add(ChatMessage(user_id=user["id"], role="assistant", content=answer))
        db.commit()
        return {"role": "assistant", "content": answer, "mode": mode}

    @application.get("/api/admin/opportunities")
    def admin_opportunities(user=Depends(admin_user), db: Session = Depends(get_db)):
        items = db.scalars(select(Opportunity).order_by(Opportunity.created_at.desc())).all()
        return {"items": [opportunity_dict(item) for item in items]}

    @application.post("/api/admin/opportunities", status_code=201, dependencies=[Depends(require_csrf)])
    def create_opportunity(payload: OpportunityCreate, user=Depends(admin_user), db: Session = Depends(get_db)):
        if payload.status == "published" and payload.verified and not payload.required_skills:
            raise HTTPException(status_code=422, detail="Add at least one required skill before publishing a scored opportunity.")
        item = Opportunity(**payload.model_dump())
        if item.verified and item.status == "published":
            item.verified_at = utc_now()
        db.add(item)
        db.commit()
        db.refresh(item)
        return opportunity_dict(item)

    @application.patch("/api/admin/opportunities/{opportunity_id}", dependencies=[Depends(require_csrf)])
    def patch_opportunity(
        opportunity_id: int,
        payload: OpportunityPatch,
        user=Depends(admin_user),
        db: Session = Depends(get_db),
    ):
        item = db.get(Opportunity, opportunity_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Opportunity not found.")
        changes = payload.model_dump(exclude_unset=True)
        content_fields = {"title", "company", "description", "required_skills", "required_education", "experience_months", "location", "state", "work_mode", "category", "opportunity_type", "paid", "stipend_min", "stipend_max", "duration_months", "application_url", "source_name", "source_url"}
        if item.verified and content_fields.intersection(changes) and "verified" not in changes:
            item.verified = False
            item.status = "pending"
        if changes.get("verified") and changes.get("status", item.status) == "published" and not changes.get("required_skills", item.required_skills):
            raise HTTPException(status_code=422, detail="Add at least one required skill before publishing a scored opportunity.")
        for key, value in changes.items():
            setattr(item, key, value)
        if item.stipend_min > item.stipend_max:
            raise HTTPException(status_code=422, detail="Maximum stipend must be at least the minimum stipend.")
        if item.verified and item.verified_at is None:
            item.verified_at = utc_now()
        if not item.verified:
            item.verified_at = None
        db.commit()
        return opportunity_dict(item)

    @application.delete("/api/admin/opportunities/{opportunity_id}", status_code=204, dependencies=[Depends(require_csrf)])
    def delete_opportunity(opportunity_id: int, user=Depends(admin_user), db: Session = Depends(get_db)):
        item = db.get(Opportunity, opportunity_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Opportunity not found.")
        db.query(Application).filter(Application.opportunity_id == item.id).delete(synchronize_session=False)
        db.delete(item)
        db.commit()

    @application.post("/api/admin/import", dependencies=[Depends(require_csrf)])
    async def import_opportunities(
        file: UploadFile = File(...),
        user=Depends(admin_user),
        db: Session = Depends(get_db),
    ):
        if not (file.filename or "").lower().endswith(".csv"):
            raise HTTPException(status_code=415, detail="Upload a CSV file.")
        contents = await file.read(2 * 1024 * 1024 + 1)
        if len(contents) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="CSV import must be 2 MB or smaller.")
        try:
            reader = csv.DictReader(io.StringIO(contents.decode("utf-8-sig")))
            if reader.fieldnames is None or not {"title", "company", "description", "application_url", "source_name", "source_url"}.issubset(reader.fieldnames):
                raise HTTPException(status_code=400, detail="CSV needs title, company, description, application_url, source_name, and source_url columns.")
            imported = 0
            errors = []
            for line_number, row in enumerate(reader, start=2):
                normalized_row = {
                    key.strip(): value.strip()
                    for key, value in row.items()
                    if key and value is not None and value.strip()
                }
                try:
                    for field in ("required_skills",):
                        normalized_row[field] = [skill.strip() for skill in normalized_row.get(field, "").split("|") if skill.strip()]
                    for field in ("paid", "verified"):
                        normalized_row[field] = str(normalized_row.get(field, "false")).lower() in {"1", "true", "yes"}
                    for field in ("experience_months", "stipend_min", "stipend_max", "duration_months"):
                        if field in normalized_row and normalized_row[field] != "":
                            normalized_row[field] = int(normalized_row[field])
                    normalized_row.setdefault("status", "pending")
                    validated = OpportunityCreate.model_validate(normalized_row)
                    if validated.status == "published" and validated.verified and not validated.required_skills:
                        raise ValueError("Add at least one required skill before publishing.")
                    item = Opportunity(**validated.model_dump())
                    if item.verified and item.status == "published":
                        item.verified_at = utc_now()
                    db.add(item)
                    imported += 1
                except (ValidationError, ValueError, TypeError, KeyError) as exc:
                    errors.append({"line": line_number, "error": str(exc)[:240]})
            db.commit()
            return {"imported": imported, "errors": errors}
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded.") from exc

    @application.get("/api/admin/users")
    def admin_users(user=Depends(admin_user), db: Session = Depends(get_db)):
        users = db.scalars(select(User).order_by(User.created_at.desc()).limit(200)).all()
        return {"items": [{"id": item.id, "email": item.email, "role": item.role, "active": item.active, "created_at": item.created_at.isoformat()} for item in users]}

    @application.get("/api/admin/metrics")
    def admin_metrics(user=Depends(admin_user), db: Session = Depends(get_db)):
        return {
            "students": db.scalar(select(func.count()).select_from(User).where(User.role == "student")) or 0,
            "active_students": db.scalar(select(func.count()).select_from(User).where(User.role == "student", User.active.is_(True))) or 0,
            "applications_tracked": db.scalar(select(func.count()).select_from(Application)) or 0,
            "assistant_messages": db.scalar(select(func.count()).select_from(ChatMessage)) or 0,
            "pending_listings": db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.status == "pending")) or 0,
            "published_listings": db.scalar(select(func.count()).select_from(Opportunity).where(*published_listing_filters())) or 0,
        }

    @application.patch("/api/admin/users/{user_id}", dependencies=[Depends(require_csrf)])
    def update_user_status(user_id: int, payload: AccountStatus, user=Depends(admin_user), db: Session = Depends(get_db)):
        account = db.get(User, user_id)
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found.")
        if account.id == user["id"] and not payload.active:
            raise HTTPException(status_code=400, detail="You cannot suspend your own administrator account.")
        account.active = payload.active
        db.commit()
        return {"id": account.id, "active": account.active}

    @application.get("/", include_in_schema=False)
    def index():
        return FileResponse(APP_DIR / "static" / "index.html")

    application.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    return application


def local_assistant_reply(message: str, profile: StudentProfile | None, jobs: list[dict]) -> str:
    lower = message.lower()
    if not profile or not profile.skills:
        return "Start by adding your education and skills or uploading a resume. I can then give evidence-based suggestions. No verified opportunities are shown until a source is reviewed."
    skills = ", ".join(item.get("name", "") for item in profile.skills[:8])
    if any(word in lower for word in ("internship", "recommend", "match", "opportunit")):
        if jobs:
            return "Based on the skills in your profile, these verified listings meet the 60% readiness threshold: " + "; ".join(f"{job['title']} at {job['company']} ({job['match']['score']}% skill readiness; gaps: {', '.join(job['match']['missing_skills']) or 'none listed'})" for job in jobs) + ". This is a transparent skills comparison, not a hiring guarantee."
        return f"Your profile currently lists {skills}. I don't have a verified opportunity at or above the 60% readiness threshold to recommend yet. Add project details or revisit after new listings are reviewed."
    if any(word in lower for word in ("resume", "cv", "improve")):
        return f"Your profile lists {skills}. Keep each resume claim tied to evidence: add the project context, what you built, and a measurable result where you can support it. The extracted details are editable in your profile."
    if any(word in lower for word in ("learn", "roadmap", "skill", "gap")):
        gaps = sorted({skill for job in jobs for skill in job["match"]["missing_skills"]})
        if gaps:
            return "The most frequent gaps across your current strong matches are " + ", ".join(gaps[:5]) + ". Your 30-day roadmap has free documentation links and weekly project tasks for these areas."
        return f"Your profile lists {skills}. Add career interests and project details so recommendations and skill-gap guidance can be more specific."
    return f"I can help with internship matches, skill gaps, resume clarity, and a learning plan. Your profile currently lists {skills}. This guided mode only uses your saved profile and verified listing data; opt into external AI in the chat controls for broader coaching."


app = create_app()
