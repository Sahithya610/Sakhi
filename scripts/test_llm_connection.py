"""Optional paid integration check. Run explicitly with: python scripts/test_llm_connection.py"""
from app.genai.config import Settings
from app.genai.llm_client import LLMClient


def main() -> None:
    client = LLMClient(Settings.from_env())
    print(client.generate_response("Reply with exactly: Gemini connection successful."))


if __name__ == "__main__":
    main()
