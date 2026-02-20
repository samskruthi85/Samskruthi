#!/usr/bin/env python3
"""
Migration: Add skills column to users table
"""
import sys
import os
sys.path.append(os.path.dirname(__file__))

from db_rdbms import get_db_connection

def migrate():
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Add skills column if it doesn't exist
        cur.execute("""
            ALTER TABLE users 
            ADD COLUMN IF NOT EXISTS skills TEXT[];
        """)
        conn.commit()
        print("✓ Successfully added 'skills' column to users table")
    except Exception as e:
        conn.rollback()
        print(f"✗ Migration failed: {e}")
        raise
    finally:
        cur.close()
        conn.close()

if __name__ == "__main__":
    migrate()
