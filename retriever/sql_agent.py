import json
import os
import re
from dotenv import load_dotenv
from groq import Groq
from vectorstore.sql_store import UserSQLStore

load_dotenv()


class SQLQueryRouter:
    def __init__(self):
        self.client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        self.model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

    def query_user_tables(self, user_id: str, user_query: str) -> dict | None:
        sql_store = UserSQLStore(user_id)
        schema_prompt = sql_store.get_schema_prompt()
        if not schema_prompt:
            return None

        system_prompt = (
            "You are a SQLite expert. Given the database tables below and a user question, "
            "determine if the question can be answered from these tables.\n"
            "Rules:\n"
            "1. If the question is NOT related to these tables, reply with exact JSON: {\"run_sql\": false}\n"
            "2. Otherwise, reply with exact JSON: {\"run_sql\": true, \"sql\": \"SELECT ...\", \"source_file\": \"...\"}\n"
            "3. Use standard SQLite syntax. Wrap table and column names in double quotes.\n"
            "4. For string/name searches, ALWAYS use case-insensitive matching like LOWER(\"first_name\") LIKE '%dulce%'.\n"
            "5. Only generate a single read-only SELECT statement.\n\n"
            f"Available Tables:\n{schema_prompt}"
        )

        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_query},
                ],
                temperature=0.0,
                max_tokens=400,
                response_format={"type": "json_object"},
            )
            decision = json.loads(resp.choices[0].message.content or "{}")
            if not decision.get("run_sql") or not decision.get("sql"):
                return None

            sql = decision["sql"]
            rows = sql_store.execute_readonly_sql(sql)
            return {
                "sql": sql,
                "rows": rows,
                "source_file": decision.get("source_file", "Spreadsheet"),
            }
        except Exception as exc:
            print(f"[SQLQueryRouter] SQL step skipped: {exc}")
            return None