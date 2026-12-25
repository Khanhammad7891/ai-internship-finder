import re


SKILL_ALIASES = {
    "c++": "C++", "cpp": "C++", "c#": "C#", "csharp": "C#", "js": "JavaScript",
    "javascript": "JavaScript", "ts": "TypeScript", "typescript": "TypeScript",
    "reactjs": "React", "react.js": "React", "react": "React", "nodejs": "Node.js",
    "node.js": "Node.js", "ml": "Machine Learning", "machine learning": "Machine Learning",
    "ai": "Artificial Intelligence", "artificial intelligence": "Artificial Intelligence",
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "mongo": "MongoDB",
    "mongodb": "MongoDB", "amazon web services": "AWS", "git/github": "Git",
    "html5": "HTML", "css3": "CSS", "rest api": "REST APIs", "rest apis": "REST APIs",
    "tailwindcss": "Tailwind CSS", "nextjs": "Next.js", "next.js": "Next.js",
}
SKILLS = sorted(
    set(SKILL_ALIASES.values())
    | {
        "Python", "Java", "C", "Go", "Rust", "PHP", "Ruby", "Kotlin", "Swift",
        "HTML", "CSS", "SQL", "React Native", "Angular", "Vue", "Django", "FastAPI",
        "Flask", "Express", "Spring Boot", "Laravel", "Next.js", "Tailwind CSS",
        "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "Docker", "Kubernetes",
        "AWS", "Azure", "Google Cloud", "Linux", "Git", "REST APIs", "GraphQL",
        "Machine Learning", "Deep Learning", "Artificial Intelligence", "Data Science",
        "Pandas", "NumPy", "TensorFlow", "PyTorch", "Scikit-learn", "OpenCV",
        "Cybersecurity", "Figma", "Embedded Systems", "IoT", "Arduino", "Excel",
        "Communication", "Problem Solving",
    }
)


def normalize_skill(value: str) -> str:
    cleaned = value.strip().lower()
    return SKILL_ALIASES.get(cleaned, next((skill for skill in SKILLS if skill.lower() == cleaned), value.strip()))


def _contains_skill(text: str, skill: str) -> bool:
    escaped = re.escape(skill)
    return bool(re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", text, re.IGNORECASE))


def extract_skills(text: str) -> list[str]:
    variants = set(SKILLS) | set(SKILL_ALIASES)
    return sorted({normalize_skill(skill) for skill in variants if _contains_skill(text, skill)})


def assess_realism(opportunity: dict) -> dict:
    penalties: list[dict] = []
    months = int(opportunity.get("experience_months") or 0)
    skills = opportunity.get("required_skills") or []
    description = str(opportunity.get("description") or "")
    if months > 12:
        penalties.append({"signal": "experience_mismatch", "penalty": 30, "detail": f"Requires {months} months of experience for an entry-level role."})
    if len(skills) > 12:
        penalties.append({"signal": "skill_overload", "penalty": 20, "detail": f"Lists {len(skills)} required skills, an unusually broad set for an early-career role."})
    if re.search(r"\bfreshers?\b", description, re.I) and months >= 24:
        penalties.append({"signal": "contradictory_experience", "penalty": 25, "detail": "Describes the role as suitable for freshers while requiring at least two years of experience."})
    if re.search(r"\b(rockstar|ninja|guru)\b", description, re.I):
        penalties.append({"signal": "vague_language", "penalty": 10, "detail": "Uses vague, non-measurable skill language."})
    score = max(0, 100 - sum(item["penalty"] for item in penalties))
    return {"score": score, "signals": penalties, "classification": "Inflated" if score < 50 else "Moderate" if score < 80 else "Realistic"}


def score_match(profile: dict, opportunity: dict) -> dict:
    candidate_skills = {
        normalize_skill(item.get("name", "") if isinstance(item, dict) else str(item)): item
        for item in profile.get("skills", [])
    }
    required = [normalize_skill(str(item)) for item in opportunity.get("required_skills", [])]
    matching = sorted(set(required) & candidate_skills.keys())
    missing = sorted(set(required) - candidate_skills.keys())
    skill_ratio = len(matching) / len(required) if required else 1.0
    proficiency = {"beginner": 1, "intermediate": 2, "advanced": 3}
    alignments = []
    for skill in matching:
        candidate = candidate_skills[skill]
        candidate_level = proficiency.get(str(candidate.get("level", "beginner")).lower(), 1) if isinstance(candidate, dict) else 1
        alignments.append(min(candidate_level / 2, 1.0))
    proficiency_alignment = sum(alignments) / len(alignments) if alignments else (1.0 if not required else 0.0)
    needed_months = int(opportunity.get("experience_months") or 0)
    experience_match = min(int(profile.get("experience_months") or 0) / needed_months, 1.0) if needed_months else 1.0
    project_text = " ".join(str(project) for project in profile.get("projects", []))
    job_text = f"{opportunity.get('title', '')} {opportunity.get('description', '')}"
    project_terms = set(extract_skills(project_text))
    job_terms = set(extract_skills(job_text))
    project_relevance = len(project_terms & job_terms) / len(project_terms | job_terms) if project_terms | job_terms else 0.0
    score = round(100 * (0.50 * skill_ratio + 0.30 * proficiency_alignment + 0.10 * experience_match + 0.10 * project_relevance))
    education = " ".join(str(item) for item in profile.get("education", [])).lower()
    required_education = str(opportunity.get("required_education") or "").strip()
    eligible = "unknown" if not required_education else ("eligible" if required_education.lower() in education else "review")
    location_preference = [str(location).lower() for location in profile.get("locations", [])]
    preferred_modes = {str(mode).lower() for mode in profile.get("work_modes", [])}
    actual_location = str(opportunity.get("location", "")).lower()
    actual_mode = str(opportunity.get("work_mode", "")).lower()
    location_match = (
        (not location_preference or actual_location in location_preference or actual_mode == "remote")
        and (not preferred_modes or actual_mode in preferred_modes)
    )
    interests = {word.lower() for item in profile.get("interests", []) for word in re.findall(r"[a-z0-9+#.]+", str(item))}
    opportunity_terms = {
        word.lower()
        for word in re.findall(r"[a-z0-9+#.]+", f"{opportunity.get('category', '')} {opportunity.get('title', '')}")
    }
    interest_match = bool(interests & opportunity_terms)
    return {
        "score": score if required else None,
        "matched_skills": matching,
        "missing_skills": missing,
        "eligibility": eligible,
        "location_match": location_match,
        "interest_match": interest_match,
        "rank_score": round(score * 0.8 + (10 if location_match else 0) + (10 if interest_match else 0), 2),
        "breakdown": {
            "skills": round(50 * skill_ratio),
            "proficiency": round(30 * proficiency_alignment),
            "experience": round(10 * experience_match),
            "projects": round(10 * project_relevance),
        },
        "explanation": f"Your profile covers {len(matching)} of {len(set(required))} listed skills." if required else "No specific skills were listed; review the role requirements before applying.",
    }


def make_roadmap(gaps: list[str]) -> dict:
    selected = gaps[:3]
    if not selected:
        selected = ["Build a portfolio project"]
    official_resources = {
        "Python": "https://docs.python.org/3/tutorial/",
        "React": "https://react.dev/learn",
        "JavaScript": "https://developer.mozilla.org/en-US/docs/Web/JavaScript",
        "Machine Learning": "https://scikit-learn.org/stable/getting_started.html",
        "Docker": "https://docs.docker.com/get-started/",
        "Git": "https://git-scm.com/book/en/v2",
    }
    weeks = []
    for index, skill in enumerate(selected):
        weeks.append({
            "week": index + 1,
            "focus": skill,
            "tasks": [
                f"Review the fundamentals of {skill} using the linked documentation.",
                f"Complete two small practice exercises with {skill}.",
                f"Build one project feature that demonstrates {skill}.",
            ],
            "resource": official_resources.get(skill, "https://developer.mozilla.org/"),
        })
    weeks.append({
        "week": 4,
        "focus": "Connect the skills in a portfolio project",
        "tasks": ["Choose a problem you care about.", "Build and document a small end-to-end project.", "Add a clear README and share the work for feedback."],
        "resource": "https://github.com/",
    })
    return {"duration_days": 30, "daily_hours": 2, "skills_covered": selected, "weekly_plan": weeks}
