import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv(override=True)

DATABASE_URL = os.getenv("POSTGRES_DATABASE_URL")

def get_db_connection():
    if not DATABASE_URL:
        raise ValueError("POSTGRES_DATABASE_URL environment variable is not set.")
    
    try:
        conn = psycopg2.connect(DATABASE_URL)
        return conn
    except Exception as e:
        print(f"Error connecting to PostgreSQL: {e}")
        raise

if __name__ == "__main__":
    # Test connection
    try:
        conn = get_db_connection()
        print("Successfully connected to PostgreSQL using psycopg2!")
        conn.close()
    except Exception as e:
        print(f"Failed to connect: {e}")
