from app.engine import assess_realism, extract_skills, normalize_skill, score_match


def test_skill_extraction_normalizes_aliases_and_respects_word_boundaries():
    assert normalize_skill("JS") == "JavaScript"
    assert extract_skills("Built a small app using JS and React.js; currently learning Python.") == [
        "JavaScript",
        "Python",
        "React",
    ]


def test_readiness_score_is_transparent_and_missing_skills_are_explicit():
    result = score_match(
        {
            "skills": [{"name": "Python", "level": "Intermediate"}],
            "experience_months": 0,
            "projects": ["Built a Python service"],
            "education": [],
        },
        {
            "required_skills": ["Python", "Java"],
            "experience_months": 0,
            "title": "Python and Java developer",
            "description": "Use Python and Java",
            "required_education": "",
            "location": "Remote",
            "work_mode": "Remote",
        },
    )
    assert result["score"] == 70
    assert result["matched_skills"] == ["Python"]
    assert result["missing_skills"] == ["Java"]
    assert result["breakdown"] == {"skills": 25, "proficiency": 30, "experience": 10, "projects": 5}


def test_inflation_result_explains_each_applied_penalty():
    assessment = assess_realism({
        "experience_months": 24,
        "required_skills": [f"Skill {index}" for index in range(13)],
        "description": "For freshers, our rockstar role requires 24 months experience.",
    })
    assert assessment["score"] == 15
    assert {item["signal"] for item in assessment["signals"]} == {
        "experience_mismatch",
        "skill_overload",
        "contradictory_experience",
        "vague_language",
    }
