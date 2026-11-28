import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from requirement_extraction import extract_job_requirements

JOB_TITLE = "Python Backend Developer"
JOB_TEXT = """
Requirements:
- Python
- FastAPI
- PostgreSQL
- REST APIs

Nice to have:
- Docker
"""

result = extract_job_requirements(JOB_TITLE, JOB_TEXT)

print("\n===== GEMINI RESULT =====")
print("kept required:", [i.name for i in result.kept.required])
print("kept preferred:", [i.name for i in result.kept.preferred])
print("dropped:", [i.name for i in result.dropped])
