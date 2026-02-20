import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()
DB_URL = "postgresql://postgres:shree_prabha@127.0.0.1:5439/postgres"

try:
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    tables = cur.fetchall()
    print("Tables in public schema:")
    for t in tables:
        print(f" - {t[0]}")
    
    # Check er_questions or question table
    cur.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'er_questions'")
    cols = cur.fetchall()
    if cols:
        print("\nColumns in er_questions:")
        for c in cols:
            print(f" - {c[0]} ({c[1]})")
    else:
        print("\ner_questions table not found.")

    cur.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'question'")
    q_cols = cur.fetchall()
    print("\nColumns in question:")
    for c in q_cols:
        print(f" - {c[0]} ({c[1]})")

    conn.close()
except Exception as e:
    print(f"Error: {e}")
