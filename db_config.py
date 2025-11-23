import pymysql

# ---------- DATABASE CONFIGURATION ----------
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "1234",       # ✅ your working MySQL password
    "database": "no_due_system",
    "cursorclass": pymysql.cursors.DictCursor
}


# ---------- GET DATABASE CONNECTION ----------
def get_db_connection():
    """
    Create and return a new database connection using PyMySQL.
    Always close the connection after use.
    """
    try:
        conn = pymysql.connect(**DB_CONFIG)
        return conn
    except Exception as e:
        print("❌ Database connection error:", e)
        return None


# ---------- QUICK TEST (Run this file directly) ----------
if __name__ == "__main__":
    try:
        conn = get_db_connection()
        if conn:
            print("✅ Connection successful!")
            with conn.cursor() as cur:
                cur.execute("SELECT DATABASE();")
                result = cur.fetchone()
                print(f"📘 Connected to database: {result['DATABASE()']}")
            conn.close()
        else:
            print("⚠️ Could not establish connection.")
    except Exception as e:
        print("❌ Error:", e)
