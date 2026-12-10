import json
import os
import re
import sqlite3


def _sanitize_identifier(name: str, fallback: str = "col") -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", name.strip().lower())
    clean = re.sub(r"_+", "_", clean).strip("_")
    if not clean or clean[0].isdigit():
        clean = f"{fallback}_{clean}" if clean else fallback
    return clean[:50]


def _infer_sql_type(values: list[str]) -> str:
    non_empty = [v for v in values if v != ""]
    if not non_empty:
        return "TEXT"
    try:
        for v in non_empty:
            int(v.replace(",", ""))
        return "INTEGER"
    except ValueError:
        pass
    try:
        for v in non_empty:
            float(v.replace(",", "").replace("₹", "").replace("$", ""))
        return "REAL"
    except ValueError:
        return "TEXT"


def _cast_value(val: str, sql_type: str):
    if val == "":
        return None
    if sql_type == "INTEGER":
        try:
            return int(val.replace(",", ""))
        except ValueError:
            return None
    if sql_type == "REAL":
        try:
            return float(val.replace(",", "").replace("₹", "").replace("$", ""))
        except ValueError:
            return None
    return val


class UserSQLStore:
    def __init__(self, user_id: str):
        self.db_path = f"data/users/{user_id}/tables.db"
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_registry()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_registry(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS _table_registry (
                    table_name TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    sheet_name TEXT NOT NULL,
                    columns_json TEXT NOT NULL,
                    row_count INTEGER NOT NULL
                )
                """
            )
            conn.commit()

    def ingest_sheet(
        self,
        source_id: str,
        source_name: str,
        sheet_name: str,
        rows: list[list],
    ) -> dict | None:
        cleaned_rows = [
            [str(cell).strip() if cell is not None else "" for cell in row]
            for row in rows
            if any(cell is not None and str(cell).strip() != "" for cell in row)
        ]
        if len(cleaned_rows) < 2:
            return None

        raw_headers = cleaned_rows[0]
        data_rows = cleaned_rows[1:]

        # Deduplicate & sanitize column names
        seen = {}
        col_names = []
        for idx, h in enumerate(raw_headers):
            base = _sanitize_identifier(h, fallback=f"col_{idx + 1}")
            if base in seen:
                seen[base] += 1
                base = f"{base}_{seen[base]}"
            else:
                seen[base] = 1
            col_names.append(base)

        # Infer column types
        col_types = []
        for c_idx in range(len(col_names)):
            col_vals = [r[c_idx] if c_idx < len(r) else "" for r in data_rows]
            col_types.append(_infer_sql_type(col_vals))

        table_name = f"t_{_sanitize_identifier(source_name[:18], 'sheet')}_{_sanitize_identifier(sheet_name[:12], 's1')}_{source_id[-4:]}"

        col_defs = ", ".join(f'"{c}" {t}' for c, t in zip(col_names, col_types))
        placeholders = ", ".join("?" for _ in col_names)
        quoted_cols = ", ".join(f'"{c}"' for c in col_names)

        inserted = 0
        with self._connect() as conn:
            conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
            conn.execute(f'CREATE TABLE "{table_name}" ({col_defs})')

            records = []
            for row in data_rows:
                vals = [
                    _cast_value(row[i] if i < len(row) else "", col_types[i])
                    for i in range(len(col_names))
                ]
                records.append(vals)

            conn.executemany(
                f'INSERT INTO "{table_name}" ({quoted_cols}) VALUES ({placeholders})',
                records,
            )
            inserted = len(records)

            schema_info = [
                {"column": c, "original_header": raw_headers[i], "type": t}
                for i, (c, t) in enumerate(zip(col_names, col_types))
            ]
            conn.execute(
                """
                INSERT OR REPLACE INTO _table_registry
                (table_name, source_id, source_name, sheet_name, columns_json, row_count)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (table_name, source_id, source_name, sheet_name, json.dumps(schema_info), inserted),
            )
            conn.commit()

        return {
            "table_name": table_name,
            "sheet_name": sheet_name,
            "columns": col_names,
            "row_count": inserted,
        }

    def get_schema_prompt(self) -> str:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM _table_registry").fetchall()
            if not rows:
                return ""

            blocks = []
            for r in rows:
                cols = json.loads(r["columns_json"])
                col_desc = ", ".join(
                    f'{c["column"]} ({c["type"]}, header: "{c["original_header"]}")'
                    for c in cols
                )
                sample = conn.execute(f'SELECT * FROM "{r["table_name"]}" LIMIT 2').fetchall()
                sample_str = [dict(s) for s in sample]
                blocks.append(
                    f'- Table: "{r["table_name"]}" (File: "{r["source_name"]}", Sheet: "{r["sheet_name"]}", Rows: {r["row_count"]})\n'
                    f"  Columns: {col_desc}\n"
                    f"  Sample rows: {json.dumps(sample_str, default=str)}"
                )
            return "\n".join(blocks)

    def execute_readonly_sql(self, sql: str) -> list[dict]:
        cleaned = sql.strip().rstrip(";")
        if not re.match(r"^(SELECT|WITH)\b", cleaned, flags=re.IGNORECASE):
            raise ValueError("Only SELECT queries are permitted.")
        if re.search(r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|ATTACH|PRAGMA|CREATE)\b", cleaned, flags=re.IGNORECASE):
            raise ValueError("Unsafe SQL keyword blocked.")

        # Enforce read-only SQLite URI mode
        uri = f"file:{os.path.abspath(self.db_path)}?mode=ro"
        with sqlite3.connect(uri, uri=True) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(cleaned)
            rows = cursor.fetchmany(50)
            return [dict(row) for row in rows]

    def delete_by_source(self, source_id: str) -> None:
        with self._connect() as conn:
            tables = conn.execute(
                "SELECT table_name FROM _table_registry WHERE source_id = ?",
                (source_id,),
            ).fetchall()
            for t in tables:
                conn.execute(f'DROP TABLE IF EXISTS "{t["table_name"]}"')
            conn.execute("DELETE FROM _table_registry WHERE source_id = ?", (source_id,))
            conn.commit()

    def clear_all(self) -> None:
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        self._init_registry()