# SQLite setup

The current setup and commands are maintained in [README.md](README.md).

- Use [Database/README.md](Database/README.md) for the rolling 90-day database, updates and coverage checks.
- `app/db.py` provides queries for the Streamlit pages and imports a CSV into a small standalone database.
- Both database formats previously used by chen and shaoyuan are supported, including the extra legacy hour columns.
- The environment variable `CIVICOS_DB_PATH` chooses the file used by the pages.

Run the current tests from the project root:

```sh
python -m unittest discover -s Database
```
