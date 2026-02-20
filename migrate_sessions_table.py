import psycopg2
import os
import sys
sys.path.append(os.path.join(os.getcwd(), "agent/src"))
from dotenv import load_dotenv
load_dotenv(override=True)

DB_URL = os.getenv("POSTGRES_DATABASE_URL")

def check_and_create_sessions_table():
    print(f"Connecting to database...")
    try:
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        
        # Check if table exists
        cur.execute("""
            SELECT EXISTS (
                SELECT FROM information_schema.tables 
                WHERE table_schema = 'interview_logic' 
                AND table_name = 'sessions'
            );
        """)
        exists = cur.fetchone()[0]
        
        if exists:
            print("Table 'interview_logic.sessions' already exists.")
            cur.execute("""
                SELECT column_name, data_type 
                FROM information_schema.columns 
                WHERE table_schema = 'interview_logic' 
                AND table_name = 'sessions';
            """)
            cols = cur.fetchall()
            print("Columns found:", cols)
            
            col_names = [col[0] for col in cols]
            
            # Ensure review column exists
            if 'review' not in col_names:
                print("Adding missing 'review' column...")
                cur.execute("ALTER TABLE interview_logic.sessions ADD COLUMN review FLOAT DEFAULT 0;")
                conn.commit()
                print("Added 'review' column.")
            
            # Ensure resume_score column exists
            if 'resume_score' not in col_names:
                print("Adding missing 'resume_score' column...")
                cur.execute("ALTER TABLE interview_logic.sessions ADD COLUMN resume_score FLOAT DEFAULT 0;")
                conn.commit()
                print("Added 'resume_score' column.")
                
            # Ensure interview_score column exists
            if 'interview_score' not in col_names:
                print("Adding missing 'interview_score' column...")
                cur.execute("ALTER TABLE interview_logic.sessions ADD COLUMN interview_score FLOAT DEFAULT 0;")
                conn.commit()
                print("Added 'interview_score' column.")

        else:
            print("Creating table 'interview_logic.sessions'...")
            cur.execute("""
                CREATE TABLE interview_logic.sessions (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id UUID NOT NULL,
                    created_at TIMESTAMP DEFAULT NOW(),
                    review FLOAT DEFAULT 0,
                    resume_score FLOAT DEFAULT 0,
                    interview_score FLOAT DEFAULT 0,
                    level TEXT,
                    FOREIGN KEY (user_id) REFERENCES interview_logic.users(id) ON DELETE CASCADE
                );
            """)
            conn.commit()
            print("Table 'interview_logic.sessions' created successfully.")
            
        cur.close()
        conn.close()
        print("Done!")
    except Exception as e:
        print(f"Error: {e}")
        import traceback; traceback.print_exc()

if __name__ == "__main__":
    check_and_create_sessions_table()
