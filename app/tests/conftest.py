from dotenv import load_dotenv

# Load the developer's .env (if any) the same way `flask run` does, so the
# database integration test can find DATABASE_URL. Variables already set in
# the environment are never overridden.
load_dotenv()
