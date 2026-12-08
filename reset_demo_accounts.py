"""Reset the four demonstration logins to the documented passwords.

Run from the project directory:
    python reset_demo_accounts.py

This changes only the demo users, not member records, payments, or attendance.
"""
from werkzeug.security import generate_password_hash
from app import db

DEMO_USERS = {
    "admin": "admin123",
    "reception": "reception123",
    "trainer": "trainer123",
    "member": "member123",
}

con = db()
try:
    for username, password in DEMO_USERS.items():
        row = con.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if row:
            con.execute(
                "UPDATE users SET password_hash = ?, active = 1 WHERE username = ?",
                (generate_password_hash(password), username),
            )
            print(f"Reset password: {username}")
        else:
            print(f"Account missing (not created): {username}. Restart app.py once first.")
    con.commit()
finally:
    con.close()

print("Done. Sign in with the demo credentials shown in README.md.")
