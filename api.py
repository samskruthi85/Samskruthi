import random
import os
import sys
import json
import io
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, Query, HTTPException, Body, File, UploadFile
from pydantic import BaseModel
import pypdf
from PIL import Image

# Add agent src to path for imports
sys.path.append(os.path.join(os.getcwd(), "agent/src"))

from db_rdbms import get_db_connection
from db_memgraph import ERManager
from agent.tools import compare_er_structure
from agent.graph import graph, State
import psycopg2.extras
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

# Add SessionMiddleware for cookie-based auth
# In production, use a secure, random secret key!
app.add_middleware(SessionMiddleware, secret_key="hackathon-secret-key", https_only=False)

# Allow CORS for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5001", "http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class GraphInput(BaseModel):
    entities: List[Dict[str, Any]]
    relationships: List[Dict[str, Any]]

class CompareInput(BaseModel):
    graph_id: str
    user_graph: GraphInput
    history: List[Dict[str, str]] = []

class SignUpInput(BaseModel):
    username: str
    password: str
    mail_id: str

class LoginInput(BaseModel):
    username: str
    password: str

@app.post("/auth/signup")
async def signup(request: Request, user_data: SignUpInput = Body(...)):
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        
        # 1. Check if email (mail_id) already exists
        check_query = "SELECT 1 FROM interview_logic.users WHERE mail_id = %s"
        cur.execute(check_query, (user_data.mail_id,))
        if cur.fetchone():
            cur.close()
            conn.close()
            raise HTTPException(status_code=400, detail="Email already registered")
            
        # 2. Insert new user
        # Note: Storing password as plain text as per current requirements. 
        # In a production app, always hash passwords!
        insert_query = """
            INSERT INTO interview_logic.users (username, password, mail_id) 
            VALUES (%s, %s, %s)
            RETURNING id, username, mail_id
        """
        cur.execute(insert_query, (user_data.username, user_data.password, user_data.mail_id))
        new_user = cur.fetchone()
        
        conn.commit()
        cur.close()
        conn.close()
        
        # Set session
        request.session["user_id"] = new_user['id']
        request.session["username"] = new_user['username']

        return {
            "message": "User registered successfully",
            "id": new_user['id'],
            "username": new_user['username'],
            "mail_id": new_user['mail_id']
        }
        
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

@app.post("/auth/login")
async def login(request: Request, credits: LoginInput = Body(...)):
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        
        # Find user by username
        query = "SELECT id, username, password, mail_id FROM interview_logic.users WHERE username = %s"
        cur.execute(query, (credits.username,))
        user = cur.fetchone()

        if not user or user['password'] != credits.password:
            cur.close()
            conn.close()
            raise HTTPException(status_code=401, detail="Invalid username or password")
        
        # Create a new session record for this login
        cur2 = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur2.execute(
            "INSERT INTO interview_logic.sessions (user_id) VALUES (%s) RETURNING session_id",
            (user['id'],)
        )
        new_session = cur2.fetchone()
        conn.commit()
        cur.close()
        cur2.close()
        conn.close()
        
        # Set session
        request.session["user_id"] = user['id']
        request.session["username"] = user['username']
        request.session["session_id"] = str(new_session['session_id'])
        
        return {
            "message": "Login successful",
            "id": user['id'],
            "username": user['username'],
            "mail_id": user['mail_id'],
            "session_id": str(new_session['session_id'])
        }
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Login error: {str(e)}")

@app.get("/auth/user")
async def get_current_user(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        
        query = "SELECT id, username, mail_id, skills FROM interview_logic.users WHERE id = %s"
        cur.execute(query, (user_id,))
        user = cur.fetchone()
        
        cur.close()
        conn.close()
        
        if not user:
            request.session.clear() # Invalid session
            raise HTTPException(status_code=401, detail="User not found")
            
        return user
    except Exception as e:
         raise HTTPException(status_code=500, detail=f"Auth error: {str(e)}")

@app.post("/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return {"message": "Logged out successfully"}

@app.post("/resume/upload")
async def upload_resume(request: Request, file: UploadFile = File(...)):
    """Upload resume, extract text, and parse skills using LLM"""
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    # Validate file type
    allowed_types = ["application/pdf", "image/png", "image/jpeg", "image/jpg"]
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail="Only PDF and image files are supported")
    
    try:
        # Read file content
        content = await file.read()
        
        # Extract text based on file type
        if file.content_type == "application/pdf":
            # PDF extraction
            pdf_file = io.BytesIO(content)
            reader = pypdf.PdfReader(pdf_file)
            text = ""
            for page in reader.pages:
                text += page.extract_text() + "\n"
        else:
            # Image OCR (fallback to simple text if tesseract not available)
            try:
                import pytesseract
                image = Image.open(io.BytesIO(content))
                text = pytesseract.image_to_string(image)
                print(text)
            except Exception as ocr_error:
                # If OCR fails, return error
                raise HTTPException(
                    status_code=500, 
                    detail=f"OCR failed. Please ensure tesseract is installed: {str(ocr_error)}"
                )
        
        if not text.strip():
            raise HTTPException(status_code=400, detail="No text could be extracted from the file")
        
        # Use LLM to extract skills and experience
        from agent.llm_factory import get_llm
        llm = get_llm()
        
        prompt = f"""Analyze the following text and determine if it is a professional resume or CV.
If it IS a resume, extract technical skills and total years of industry/professional experience.

Rules for Experience Calculation:
1. Only count time spent in professional roles, internships, or industry positions.
2. DO NOT count the duration of degree programs or general education as experience.
3. If the candidate is a current student or a recent graduate without a full-time job record, their experience is likely 0 or only includes the duration of their internships.
4. Total years should be a number (e.g., 0, 0.5, 2). (Current year is 2026).

Resume text:
{text[:3000]}  

Return ONLY a JSON object:
{{
  "is_resume": true, // boolean, true if text looks like a CV/Resume
  "skills": ["Python", "JavaScript", "SQL"],
  "years_of_experience": 0
}}"""
        
        response = llm.invoke(prompt)
        raw_response = response.content.strip()
        
        # Parse JSON response
        try:
            # Remove markdown code blocks if present
            clean_json = raw_response
            if clean_json.startswith("```"):
                clean_json = clean_json.split("\n", 1)[1].rsplit("\n```", 1)[0]
            data = json.loads(clean_json)
            
            is_resume = data.get("is_resume", False)
            skills = data.get("skills", [])
            years = float(data.get("years_of_experience", 0))

            # Validation Logic
            if not is_resume:
                raise HTTPException(status_code=400, detail="The uploaded file does not appear to be a valid resume. Please upload a professional CV or resume.")
            
            if not skills:
                 raise HTTPException(status_code=400, detail="Could not extract any technical skills. Please ensure your resume lists your technical skills clearly.")

        except HTTPException as he:
            raise he
        except Exception as parse_error:
            print(f"LLM Parse Error: {parse_error}. Response: {raw_response}")
            raise HTTPException(status_code=500, detail="Failed to parse resume content. Please try a different format.")
        
        # Calculate experience level
        if years < 3:
            exp_level = "beginner"
        elif years < 8:
            exp_level = "intermediate"
        else:
            exp_level = "advanced"
        
        # Update user's skills and level in database
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        
        update_query = "UPDATE interview_logic.users SET skills = %s, experience_level = %s WHERE id = %s"
        cur.execute(update_query, (skills, exp_level, user_id))
        
        # --- Resume Scoring Logic ---
        # Base score: 30 points for having a valid resume
        # Experience bonus: up to 30 points (10 per year, capped at 3 years)
        # Skill breadth bonus: up to 40 points (4 per skill, capped at 10 skills)
        exp_bonus = min(years * 10, 30)
        skill_bonus = min(len(skills) * 4, 40)
        resume_score = 30 + exp_bonus + skill_bonus
        resume_score = round(min(resume_score, 100), 2)
        
        # Update the current session's resume_score and review
        session_id = request.session.get("session_id")
        if session_id:
            cur.execute(
                """UPDATE interview_logic.sessions 
                   SET resume_score = %s, review = %s
                   WHERE session_id = %s""",
                (resume_score, resume_score, session_id)
            )
        
        conn.commit()
        cur.close()
        conn.close()
        
        return {
            "message": "Resume processed successfully",
            "skills": skills,
            "years_of_experience": years,
            "experience_level": exp_level,
            "resume_score": resume_score
        }
        
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing resume: {str(e)}")


class AnalysisUpdate(BaseModel):
    analysis: str  # REJECTED | MALPRACTICED | CONSIDERED | ACCEPTED

@app.patch("/sessions/analysis")
async def update_session_analysis(request: Request, body: AnalysisUpdate = Body(...)):
    """Update the analysis column for the current session."""
    session_id = request.session.get("session_id")
    if not session_id:
        raise HTTPException(status_code=401, detail="No active session")

    allowed = {"REJECTED", "MALPRACTICED", "CONSIDERED", "ACCEPTED"}
    if body.analysis not in allowed:
        raise HTTPException(status_code=400, detail=f"analysis must be one of {allowed}")

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "UPDATE interview_logic.sessions SET analysis = %s WHERE session_id = %s",
            (body.analysis, session_id)
        )
        conn.commit()
        cur.close()
        conn.close()
        return {"message": f"Session analysis updated to {body.analysis}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/questions/adaptive/chapters")
def get_adaptive_chapters(request: Request):
    """
    Returns matched chapters based on user's skills and experience level.
    """
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        
        # 1. Fetch user skills and experience_level
        cur.execute("SELECT skills, experience_level FROM interview_logic.users WHERE id = %s", (user_id,))
        user_data = cur.fetchone()
        
        if not user_data or not user_data['experience_level']:
            cur.close()
            conn.close()
            return {"chapters": [], "experience_level": None, "message": "Please upload resume first"}
        
        skills = user_data['skills'] or []
        level_name = user_data['experience_level']

        # 2. Find domain matching the level
        cur.execute("SELECT id, experience_range FROM interview_logic.domain WHERE domain_level = %s", (level_name,))
        domain = cur.fetchone()
        if not domain:
            cur.close()
            conn.close()
            return {"chapters": [], "experience_level": level_name, "message": "No domain found for your level"}
        
        domain_id = domain['id']
        exp_range = domain['experience_range']

        # 3. Find all chapters for that domain
        cur.execute("""
            SELECT chapter 
            FROM interview_logic.chapter 
            WHERE domain_id = %s AND experience_level = %s
        """, (domain_id, exp_range))
        all_chapters = [ch['chapter'] for ch in cur.fetchall()]

        # 4. Semantic Filter chapters using LLM
        matched_chapters = []
        if skills and all_chapters:
            from agent.llm_factory import get_llm
            llm = get_llm()
            
            mapping_prompt = f"""You are an expert technical recruiter. 
Match the following candidate skills to the most relevant technical interview chapters.

Candidate Skills: {json.dumps(skills)}
Available Chapters: {json.dumps(all_chapters)}

Task: Identify which chapters are directly relevant to the candidate's skills.
Return ONLY a JSON array of the matched chapter names. 
If no clear match exists, return an empty array [].
DO NOT use generic fallbacks or limit to a fixed number. Only return truly relevant matches.

Return format: ["Chapter Name 1", "Chapter Name 2"]"""
            
            try:
                mapping_res = llm.invoke(mapping_prompt)
                mapping_text = mapping_res.content.strip()
                if mapping_text.startswith("```"):
                    mapping_text = mapping_text.split("\n", 1)[1].rsplit("\n```", 1)[0]
                matched_chapters = json.loads(mapping_text)
            except Exception as e:
                print(f"Semantic mapping error: {e}")
                # Fallback to substring matching if LLM fails
                for ch_name in all_chapters:
                    if any(skill.lower() in ch_name.lower() or ch_name.lower() in skill.lower() for skill in skills):
                        matched_chapters.append(ch_name)
        
        cur.close()
        conn.close()
        
        return {
            "experience_level": level_name,
            "experience_range": exp_range,
            "chapters": matched_chapters
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/questions/adaptive/questions")
def get_adaptive_questions(request: Request, chapter: str = Query(...)):
    """
    Generates 5 questions for a specific chapter using LLM.
    """
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT experience_level FROM interview_logic.users WHERE id = %s", (user_id,))
        user_data = cur.fetchone()
        level_name = user_data['experience_level'] if user_data else "intermediate"
        cur.close()
        conn.close()

        from agent.llm_factory import get_llm
        llm = get_llm()
        
        prompt = f"""Generate 5 technical interview questions for the chapter: "{chapter}".
The candidate is at a "{level_name}" level.
Return ONLY a JSON array of 5 strings.
Return format: ["Q1", "Q2", "Q3", "Q4", "Q5"]"""
        
        response = llm.invoke(prompt)
        q_text = response.content.strip()
        
        if q_text.startswith("```"):
            q_text = q_text.split("\n", 1)[1].rsplit("\n```", 1)[0]
        
        questions = json.loads(q_text)
        
        return {
            "chapter": chapter,
            "level": level_name,
            "questions": questions
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generating questions: {str(e)}")

@app.get("/questions/random")
def get_random_questions(request: Request):
    """
    Deprecated: Redirects user to the new adaptive experience if possible.
    """
    return {"message": "Please use /questions/adaptive/chapters for the new flow."}

@app.post("/interviews/adaptive/chat")
async def adaptive_chat(
    request: Request,
    data: Dict[str, Any] = Body(...)
):
    """
    Comprehensive adaptive technical interview endpoint.
    Supports multi-skill sessions, dynamic question limits,
    rotating formats, and difficulty scaling.
    Now integrates DB questions (FIB, MCQ, GQ) and validation.
    """
    topic_context = data.get("chapter")
    history = data.get("history", [])
    session_id = data.get("session_id") or request.session.get("session_id")
    
    if not topic_context:
        raise HTTPException(status_code=400, detail="Topic context is required")

    topics = [topic_context] if isinstance(topic_context, str) else topic_context
    num_skills = len(topics)
    user_level = data.get("level", "Beginner")
    
    questions_asked = sum(1 for msg in history if msg["role"] == "assistant")
    
    if num_skills <= 8:
        TOTAL_LIMIT = 10
    else:
        TOTAL_LIMIT = min(20, num_skills + 2)

    # --- Short-circuit: Limit Reached ---
    if questions_asked >= TOTAL_LIMIT:
        transition_res = {
            "feedback": "Excellent work on the technical questions! You've covered a great range of topics.",
            "question": "We'll now move on to the ER Design phase. Please design an Entity-Relationship diagram based on the scenario provided.",
            "topic": "Transition",
            "format": "CONVERSATIONAL",
            "is_finished": True,
            "trigger_er_phase": True,
            "summary": ""
        }
        updated_history = history + [{"role": "assistant", "content": json.dumps(transition_res)}]
        return {
            "data": transition_res,
            "history": updated_history,
            "is_finished": True,
            "question_number": questions_asked + 1,
            "total_questions": TOTAL_LIMIT,
            "trigger_er_phase": True
        }

    from agent.llm_factory import get_llm
    llm = get_llm()

    # --- 1. Validate Previous Answer ---
    prev_meta = {}
    if history and history[-1]["role"] == "user":
        if len(history) >= 2 and history[-2]["role"] == "assistant":
            try:
                prev_content = json.loads(history[-2]["content"])
                prev_meta = prev_content.get("meta", {})
            except:
                pass

    user_input = history[-1]["content"] if history and history[-1]["role"] == "user" else ""
    feedback = ""
    
    if user_input and prev_meta:
        ideal_answer = prev_meta.get("ideal_answer")
        q_type = prev_meta.get("type", "CONVERSATIONAL")
        
        # We only strictly validate specific types or if an ideal answer exists
        if ideal_answer:
            val_prompt = f"""User Answer: "{user_input}"
Ideal Answer: "{ideal_answer}"
Question Type: {q_type}

Evaluate the user's answer.
If it is correct or conceptually sound, start with "Correct."
If incorrect, start with "Incorrect." and provide the correct answer/explanation.
Keep it conversational and brief (max 2 sentences)."""
            try:
                val_res = await llm.ainvoke([{"role": "user", "content": val_prompt}])
                feedback = val_res.content.strip()
            except Exception as e:
                print(f"Validation error: {e}")

    # --- 2. Determine Next Question Type & Source ---
    # Pattern per 10 questions: 
    # Q3 (idx 2): FIB (DB)
    # Q7 (idx 6): MCQ (DB)
    # Others: Mixed DB-GQ (40%) and LLM (60%)
    
    current_idx = questions_asked % 10
    next_type = "CONVERSATIONAL"
    use_db = False
    
    if current_idx == 2:
        next_type = "FIB"
        use_db = True
    elif current_idx == 6:
        next_type = "MCQ"
        use_db = True
    else:
        import random
        if random.random() < 0.4:
            next_type = "GQ"
            use_db = True
        else:
            next_type = "CONVERSATIONAL" # LLM Generated
            use_db = False

    # --- 3. Fetch (DB) or Generate (LLM) Question ---
    next_question_data = None
    
    if use_db:
        try:
            conn = get_db_connection()
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            
            # Get used question IDs to avoid repeats
            used_ids = []
            for msg in history:
                if msg["role"] == "assistant":
                    try:
                        c = json.loads(msg["content"])
                        if "meta" in c and "id" in c["meta"]:
                            used_ids.append(c["meta"]["id"])
                    except:
                        pass
            
            selected_chapter = topics[questions_asked % len(topics)]
            db_type = "FIB" if next_type == "FIB" else "MCQ" if next_type == "MCQ" else "GQ"
            
            # Try to find a question from the current chapter, or fallback to any topic in list
            # We use ANY(%s) for chapter matching if we wanted to broaden, but let's stick to rotation
            query = """
                SELECT q.id, q.question_text, q.ideal_answer, q.options, q.type
                FROM interview_logic.questions q
                JOIN interview_logic.chapter c ON q.chapter_id = c.id
                WHERE c.chapter = %s 
                  AND q.type = %s 
                  AND q.id::text != ALL(%s)
                ORDER BY RANDOM()
                LIMIT 1
            """
            cur.execute(query, (selected_chapter, db_type, used_ids))
            row = cur.fetchone()
            
            # Fallback: if no question found for specific chapter, try any chapter in the topics list
            if not row and len(topics) > 1:
                query_fallback = """
                    SELECT q.id, q.question_text, q.ideal_answer, q.options, q.type
                    FROM interview_logic.questions q
                    JOIN interview_logic.chapter c ON q.chapter_id = c.id
                    WHERE c.chapter = ANY(%s)
                      AND q.type = %s 
                      AND q.id::text != ALL(%s)
                    ORDER BY RANDOM()
                    LIMIT 1
                """
                cur.execute(query_fallback, (topics, db_type, used_ids))
                row = cur.fetchone()

            cur.close()
            conn.close()
            
            if row:
                # Format options for frontend
                options_list = None
                if db_type == "MCQ" and row["options"]:
                    opts = row["options"]
                    sorted_keys = sorted(opts.keys())
                    options_list = [opts[k] for k in sorted_keys]

                next_question_data = {
                    "question": row["question_text"],
                    "format": "MCQ" if db_type == "MCQ" else "FILL_IN_THE_BLANK" if db_type == "FIB" else "CONVERSATIONAL",
                    "options": options_list,
                    "meta": {
                        "id": str(row["id"]),
                        "ideal_answer": row["ideal_answer"],
                        "type": db_type
                    }
                }
        except Exception as e:
            print(f"DB Fetch Error: {e}")
            # Fallback to LLM will happen automatically since next_question_data is None

    if not next_question_data:
        # LLM Generation Logic
        gen_prompt = f"""You are a senior technical interviewer.
Current Topic: {topics[questions_asked % len(topics)]}
Previous User Answer: "{user_input}"
Feedback Validation: "{feedback}"

Task: Generate the next interview question.
Target Format: {next_type}

Return JSON:
{{
  "feedback": "Use the provided feedback validation if available, else generate conversational feedback.",
  "question": "...",
  "format": "{'MCQ' if next_type == 'MCQ' else 'FILL_IN_THE_BLANK' if next_type == 'FIB' else 'CONVERSATIONAL'}",
  "options": ["Opt1", "Opt2", "Opt3", "Opt4"] (include ONLY if MCQ),
  "meta": {{ "ideal_answer": "Short ideal answer for validation", "type": "{next_type}" }}
}}
"""
        try:
             # Reset messages context for generation
             gen_messages = [{"role": "system", "content": gen_prompt}]
             response = await llm.ainvoke(gen_messages)
             gen_text = response.content.strip()
             if gen_text.startswith("```"):
                 gen_text = gen_text.split("\n", 1)[1].rsplit("\n```", 1)[0]
             next_question_data = json.loads(gen_text)
             
             if "meta" not in next_question_data:
                 next_question_data["meta"] = {"type": next_type}
        except Exception as e:
            print(f"Gen error: {e}")
            next_question_data = {
                "feedback": feedback,
                "question": "Could you explain your experience with data pipelines?",
                "format": "CONVERSATIONAL",
                "meta": {}
            }

    # --- 4. Final Assembly ---
    # Ensure feedback is present (if DB question was used, we calculated feedback separately)
    if "feedback" not in next_question_data or not next_question_data["feedback"]:
        next_question_data["feedback"] = feedback

    next_question_data["topic"] = topics[questions_asked % len(topics)]
    next_question_data["is_finished"] = False
    
    # Clean up options if null
    if not next_question_data.get("options"):
        next_question_data.pop("options", None)

    response_json = json.dumps(next_question_data)
    updated_history = history + [{"role": "assistant", "content": response_json}]

    return {
        "data": next_question_data,
        "history": updated_history,
        "is_finished": False,
        "question_number": questions_asked + 1,
        "total_questions": TOTAL_LIMIT
    }

@app.get("/interviews/er/question")
async def get_er_question(level: str = Query("Beginner")):
    """
    Fetches a difficulty-matched ER diagram question.
    """
    # Map experience level to difficulty_level (Easy, Medium, Hard)
    level_map = {
        "Beginner": "Easy",
        "Intermediate": "Medium",
        "Advanced": "Hard"
    }
    diff_level = level_map.get(level, "Easy")
    
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        
        query = "SELECT id, question_text, graph_id FROM interview_logic.er_questions WHERE difficulty_level = %s"
        cur.execute(query, (diff_level,))
        questions = cur.fetchall()
        
        conn.close()
        
        if not questions:
            # Fallback to any question
            conn = get_db_connection()
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT id, question_text, graph_id FROM interview_logic.er_questions LIMIT 1")
            questions = cur.fetchall()
            conn.close()

        if not questions:
            raise HTTPException(status_code=404, detail="No ER questions found")
            
        return random.choice(questions)
    except Exception as e:
        print(f"Error fetching ER question: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/interviews/er/submit")
async def submit_er_diagram(data: Dict[str, Any] = Body(...)):
    """
    Compares user's ER diagram with golden graph and stores results.
    """
    graph_id = data.get("graph_id")
    user_graph = data.get("user_graph") # {entities: [], relationships: []}
    history = data.get("history", [])
    
    if not graph_id:
        raise HTTPException(status_code=400, detail="graph_id is required")

    try:
        # 1. Fetch Golden Graph from Memgraph
        er_manager = ERManager()
        db_entities = er_manager.get_entities(graph_id)
        db_relationships = er_manager.get_relationships(graph_id)
        er_manager.close()
        
        # 2. Compare
        diff = compare_er_structure(
            db_entities, 
            db_relationships, 
            user_graph.get("entities", []), 
            user_graph.get("relationships", [])
        )
        
        # 3. Store Diff JSON in results folder
        os.makedirs("results", exist_ok=True)
        file_path = f"results/diff_{graph_id}_{random.randint(1000, 9999)}.json"
        with open(file_path, "w") as f:
            json.dump({
                "graph_id": graph_id,
                "user_graph": user_graph,
                "diff": diff
            }, f, indent=2)
            
        # 4. Generate LLM follow-up
        from agent.llm_factory import get_llm
        llm = get_llm()
        
        # Determine turns remaining (3-4 questions)
        er_assistant_turns = sum(1 for msg in history if "ER_FOLLOWUP_assistant" == msg.get("role", ""))
        
        system_instr = f"""You are an ER Design expert reviewing a user's diagram.
The comparison with the golden graph revealed the following differences:
{json.dumps(diff, indent=2)}

GOAL: Conduct a 3-4 turn discussion to understand their choices and steer them toward the correct design.
- Turn {er_assistant_turns + 1} of 4.

JSON RESPONSE:
{{
  "feedback": "Technical commentary on their attempt",
  "question": "The next probing question",
  "is_finished": { "true" if er_assistant_turns >= 3 else "false" },
  "summary": "Final evaluation summary (only if is_finished is true)"
}}"""

        # Re-format history for LLM
        messages = [{"role": "system", "content": system_instr}]
        for msg in history:
            messages.append({"role": msg["role"].replace("ER_FOLLOWUP_", ""), "content": msg["content"]})

        response = await llm.ainvoke(messages)
        raw_res = response.content.strip()
        if raw_res.startswith("```"):
            raw_res = raw_res.split("\n", 1)[1].rsplit("\n```", 1)[0]
            
        parsed_res = json.loads(raw_res)
        
        return {
            "diff": diff,
            "data": parsed_res,
            "history": history + [
                {"role": "user", "content": "Submitted ER Diagram"},
                {"role": f"ER_FOLLOWUP_assistant", "content": raw_res}
            ],
            "is_finished": parsed_res.get("is_finished", False)
        }
        
    except Exception as e:
        print(f"ER Submit error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/interviews/er/chat")
async def er_chat_followup(request: Request, data: Dict[str, Any] = Body(...)):
    """
    Subsequent chat turns for ER discussion.
    """
    graph_id = data.get("graph_id")
    history = data.get("history", [])
    diff = data.get("diff", {})
    session_id = data.get("session_id") or request.session.get("session_id")
    
    # Logic similar to submit_er_diagram LLM part
    er_assistant_turns = sum(1 for msg in history if "ER_FOLLOWUP_assistant" == msg.get("role", ""))
    is_er_finished = er_assistant_turns >= 3
    
    from agent.llm_factory import get_llm
    llm = get_llm()
    
    system_instr = f"""You are an ER Design expert.
Differences from golden graph: {json.dumps(diff, indent=2)}
Conduct a discussion (Turn {er_assistant_turns + 1} of 4).
Return ONLY raw JSON (no markdown): {{"feedback": "...", "question": "...", "is_finished": {"true" if is_er_finished else "false"}, "summary": "..."}}"""

    messages = [{"role": "system", "content": system_instr}]
    for msg in history:
        role = msg["role"]
        if "assistant" in role: role = "assistant"
        if "user" in role: role = "user"
        messages.append({"role": role, "content": msg["content"]})
        
    response = await llm.ainvoke(messages)
    raw_res = response.content.strip()
    if raw_res.startswith("```"):
        raw_res = raw_res.split("\n", 1)[1].rsplit("\n```", 1)[0]
    if "{" in raw_res:
        raw_res = raw_res[raw_res.find("{"):raw_res.rfind("}")+1]
    
    parsed_res = json.loads(raw_res)
    
    # Force is_finished based on turn count (don't trust LLM)
    if is_er_finished:
        parsed_res["is_finished"] = True

    updated_history = history + [{"role": "ER_FOLLOWUP_assistant", "content": raw_res}]

    # --- Interview Scoring on ER completion ---
    if parsed_res.get("is_finished") and session_id:
        try:
            score_prompt = f"""You are evaluating a technical interview that included an ER Design phase.
Based on the ER discussion below, give a performance score from 0 to 100.

ER Differences from golden graph: {json.dumps(diff)}

Conversation:
{chr(10).join([f"{m['role'].upper()}: {m['content']}" for m in updated_history[-10:]])}

Scoring criteria:
- Correctness of ER design (40 points)
- Understanding of relationships and cardinality (30 points)
- Ability to reason and improve based on feedback (30 points)

Return ONLY a JSON: {{"interview_score": 75, "justification": "Brief reason"}}"""
            score_response = await llm.ainvoke([{"role": "user", "content": score_prompt}])
            score_raw = score_response.content.strip()
            if "{" in score_raw:
                score_raw = score_raw[score_raw.find("{"):score_raw.rfind("}")+1]
            score_data = json.loads(score_raw)
            interview_score = float(score_data.get("interview_score", 50))
            interview_score = max(0, min(100, interview_score))

            conn = get_db_connection()
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT resume_score FROM interview_logic.sessions WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            resume_score = float(row['resume_score']) if row else 0
            blended_review = round((resume_score * 0.4) + (interview_score * 0.6), 2)

            # Determine analysis outcome based on interview_score
            if interview_score < 60:
                analysis_value = "REJECTED"
            elif interview_score <= 80:
                analysis_value = "CONSIDERED"
            else:
                analysis_value = "ACCEPTED"

            cur.execute(
                """UPDATE interview_logic.sessions 
                   SET interview_score = %s, review = %s, analysis = %s
                   WHERE session_id = %s""",
                (interview_score, blended_review, analysis_value, session_id)
            )
            conn.commit()
            cur.close()
            conn.close()
            parsed_res["interview_score"] = interview_score
            parsed_res["final_review"] = blended_review
            print(f"ER scoring complete: interview_score={interview_score}, review={blended_review}, analysis={analysis_value}")
        except Exception as score_err:
            print(f"ER Scoring error (non-fatal): {score_err}")

    return {
        "data": parsed_res,
        "history": updated_history,
        "is_finished": parsed_res.get("is_finished", False)
    }

@app.post("/interviews/compare")
async def compare_and_interview(
    data: CompareInput = Body(...)
):
    try:
        # 4. Invoke LangGraph for the next question
        # Comparison and fetching are now handled inside the graph's preprocessor node
        initial_state = State(
            graph_id=data.graph_id,
            user_graph=data.user_graph.model_dump(),
            history=data.history,
            current_question=None,
            is_finished=False
        )
        
        result = await graph.ainvoke(initial_state)

        return {
            "diff": result.get("diff"),
            "next_question": result.get("current_question"),
            "history": result.get("history"),
            "is_finished": result.get("is_finished")
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error in comparison/interview: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
