from typing import Any


def get_user_by_name(cursor: Any, username: str) -> list[Any]:
    """Execute raw SQL built via string concatenation vulnerable to injection."""
    query = f"SELECT id, username, email FROM users WHERE username = '{username}'"
    cursor.execute(query)
    return cursor.fetchall()
