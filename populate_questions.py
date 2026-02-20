"""
populate_questions.py

Populates interview_logic.questions with 30 questions per chapter:
  - 10 General Questions (GQ)
  - 10 Fill-in-the-Blank (FIB)
  - 10 Multiple Choice Questions (MCQ)

Each question has an ideal_answer. MCQ questions also have options stored as JSONB.
Skips chapters that already have questions.
"""

import json
import uuid
import sys
import time
from db_rdbms import get_db_connection
import psycopg2.extras

# ── LLM setup (reuse existing factory) ──────────────────────────────────────
import os
sys.path.insert(0, os.path.join(os.getcwd(), "agent/src"))
from agent.llm_factory import get_llm

llm = get_llm()

# ── Prompt ───────────────────────────────────────────────────────────────────
PROMPT_TEMPLATE = """You are an expert technical interviewer creating interview questions for a data engineering / data science role.

Chapter: "{chapter}"
Experience Level: {exp_label} ({experience_level} years)

Generate exactly 30 questions for this chapter:
  - 10 General Questions (type: GQ) — open-ended conceptual or scenario questions
  - 10 Fill-in-the-Blank (type: FIB) — a sentence with one key term replaced by ___
  - 10 Multiple Choice Questions (type: MCQ) — 4 options (A/B/C/D), exactly one correct

Return ONLY a valid JSON array (no markdown, no explanation) with exactly 30 objects:

[
  {{
    "type": "GQ",
    "question_text": "...",
    "ideal_answer": "...",
    "options": null
  }},
  {{
    "type": "FIB",
    "question_text": "The process of moving data from source to destination is called ___.",
    "ideal_answer": "ETL (Extract, Transform, Load)",
    "options": null
  }},
  {{
    "type": "MCQ",
    "question_text": "Which of the following is a columnar storage format?",
    "ideal_answer": "B",
    "options": {{"A": "CSV", "B": "Parquet", "C": "JSON", "D": "XML"}}
  }}
]

Rules:
- Questions must be specific to the chapter topic and appropriate for the experience level.
- FIB questions must contain exactly one ___ placeholder.
- MCQ ideal_answer must be the letter (A/B/C/D) of the correct option.
- All 30 questions must be unique.
- Return ONLY the JSON array, nothing else.
"""

EXP_LABELS = {
    "0-3": "Beginner",
    "3-8": "Intermediate",
    "8+":  "Advanced",
}


def parse_llm_response(raw: str) -> list:
    """Extract JSON array from LLM response, handling markdown fences."""
    text = raw.strip()
    if text.startswith("```"):
        # Strip opening fence (```json or ```)
        text = text.split("\n", 1)[1]
        # Strip closing fence
        if "```" in text:
            text = text.rsplit("```", 1)[0]
    # Find first [ and last ]
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON array found in response. Raw: {raw[:300]}")
    return json.loads(text[start:end+1])


def generate_questions(chapter: str, experience_level: str) -> list:
    exp_label = EXP_LABELS.get(experience_level, experience_level)
    prompt = PROMPT_TEMPLATE.format(
        chapter=chapter,
        experience_level=experience_level,
        exp_label=exp_label,
    )
    response = llm.invoke(prompt)
    questions = parse_llm_response(response.content)

    # Validate count
    if len(questions) != 30:
        print(f"  ⚠  Got {len(questions)} questions instead of 30 — will use what we have")

    # Validate types
    type_counts = {"GQ": 0, "FIB": 0, "MCQ": 0}
    for q in questions:
        t = q.get("type", "").upper()
        q["type"] = t
        if t in type_counts:
            type_counts[t] += 1

    print(f"  → GQ:{type_counts['GQ']}  FIB:{type_counts['FIB']}  MCQ:{type_counts['MCQ']}")
    return questions


def insert_questions(cur, chapter_id: str, experience_level: str, questions: list):
    inserted = 0
    for q in questions:
        q_id = str(uuid.uuid4())
        options_json = json.dumps(q["options"]) if q.get("options") else None
        cur.execute(
            """
            INSERT INTO interview_logic.questions
                (id, chapter_id, experience_level, question_text, ideal_answer, type, options)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                q_id,
                chapter_id,
                experience_level,
                q.get("question_text", ""),
                q.get("ideal_answer", ""),
                q.get("type", "GQ"),
                options_json,
            ),
        )
        inserted += 1
    return inserted


def main():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # Fetch all chapters
    cur.execute("SELECT id, chapter, experience_level FROM interview_logic.chapter ORDER BY experience_level, chapter")
    chapters = cur.fetchall()
    print(f"Found {len(chapters)} chapters to process.\n")

    total_inserted = 0
    failed = []

    for idx, ch in enumerate(chapters, 1):
        chapter_id = str(ch["id"])
        chapter_name = ch["chapter"]
        exp_level = ch["experience_level"]

        # Skip if already populated
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM interview_logic.questions WHERE chapter_id = %s",
            (chapter_id,)
        )
        existing = cur.fetchone()["cnt"]
        if existing > 0:
            print(f"[{idx}/{len(chapters)}] SKIP  '{chapter_name}' ({exp_level}) — {existing} questions already exist")
            continue

        print(f"[{idx}/{len(chapters)}] Generating for '{chapter_name}' ({exp_level}) ...")

        try:
            questions = generate_questions(chapter_name, exp_level)
            n = insert_questions(cur, chapter_id, exp_level, questions)
            conn.commit()
            total_inserted += n
            print(f"  ✓  Inserted {n} questions\n")
        except Exception as e:
            conn.rollback()
            print(f"  ✗  FAILED: {e}\n")
            failed.append((chapter_name, exp_level, str(e)))

        # Small delay to avoid rate limits
        time.sleep(1)

    cur.close()
    conn.close()

    print("=" * 60)
    print(f"Done! Total questions inserted: {total_inserted}")
    if failed:
        print(f"\nFailed chapters ({len(failed)}):")
        for name, lvl, err in failed:
            print(f"  - '{name}' ({lvl}): {err}")
    else:
        print("All chapters processed successfully.")


if __name__ == "__main__":
    main()
