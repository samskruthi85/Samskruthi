import psycopg2

def get_conn(url):
    try:
        conn = psycopg2.connect(url)
        return conn
    except Exception as e:
        print(f"Error connecting to {url}: {e}")
        return None

def inspect():
    db_url = "postgresql://postgres:postgres@localhost:5434/ai_interviewer"
    print(f"\n=== Inspecting Database: ai_interviewer on port 5434 ===")
    conn = get_conn(db_url)
    if not conn: return
    cur = conn.cursor()
    
    print(f"Checking columns of public.question:")
    cur.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'question' ORDER BY column_name;")
    cols = cur.fetchall()
    for col in cols:
        print(f"  - {col[0]} ({col[1]})")
    
    cur.close()
    conn.close()

if __name__ == "__main__":
    inspect()
