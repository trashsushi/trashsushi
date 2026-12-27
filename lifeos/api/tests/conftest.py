import os

# Tests wipe the database, so the URL is a separate variable from the app's own.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://lifeos:lifeos@localhost:5432/lifeos_test"
)
os.environ["SESSION_SECRET"] = "test-secret-test-secret-test-secret"
os.environ["LIFEOS_ENV"] = "dev"
os.environ["OPENAI_MODEL"] = "test-model"
os.environ["OPENAI_API_KEY"] = "test"
os.environ["MONTHLY_ANALYSES"] = "3"
os.environ["GOOGLE_CLIENT_ID"] = "test-client"
os.environ["GOOGLE_CLIENT_SECRET"] = "test-client-secret"
