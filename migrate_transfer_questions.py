import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv(override=True)

# Source DB: Docker er_questions_source on port 5436 (fixed to avoid port 5432 conflicts)
SOURCE_DB_URL = os.getenv("SOURCE_DATABASE_URL", "postgresql://shreeprabha:shree_prabha@localhost:5436/postgres")

# Target DB: ai_interviewer on port 5434 (via SSH tunnel)
TARGET_DB_URL = os.getenv("TARGET_DATABASE_URL", "postgresql://postgres:postgres@localhost:5434/ai_interviewer")

def transfer_data():
    source_conn = None
    target_conn = None
    try:
        print(f"--- Connection Details ---")
        print(f"Source: {SOURCE_DB_URL.replace('shree_prabha', '****')}")
        print(f"Target: {TARGET_DB_URL.replace('postgres', '****')}")
        print(f"--------------------------")

        print("Connecting to source database...")
        source_conn = psycopg2.connect(SOURCE_DB_URL)
        source_cur = source_conn.cursor(cursor_factory=RealDictCursor)

        print("Connecting to target database...")
        target_conn = psycopg2.connect(TARGET_DB_URL)
        target_cur = target_conn.cursor()

        # 1. Fetch data from source (er_questions table)
        print("Fetching questions from interview_logic.er_questions...")
        source_cur.execute("SELECT question_text, graph_id FROM interview_logic.er_questions")
        source_rows = source_cur.fetchall()
        print(f"Found {len(source_rows)} questions in source.")

        # 2. Update data in target (question table)
        print("Updating freetext in target questions based on matching question_text...")
        update_query = """
            UPDATE public.question 
            SET freetext = %s 
            WHERE TRIM(question_text) = %s 
            AND question_type = 'design_diagram'
        """
        
        updated_count = 0
        for row in source_rows:
            q_text = row['question_text'].strip()
            g_id = row['graph_id']
            
            target_cur.execute(update_query, (g_id, q_text))
            if target_cur.rowcount > 0:
                updated_count += target_cur.rowcount
        
        target_conn.commit()
        print(f"Successfully updated {updated_count} questions in target.")

    except Exception as e:
        if target_conn:
            target_conn.rollback()
        print(f"Error during migration: {e}")
    finally:
        if source_conn:
            source_conn.close()
        if target_conn:
            target_conn.close()

if __name__ == "__main__":
    transfer_data()
