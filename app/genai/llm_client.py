import os 
from dotenv import load_dotenv 
from google import genai 

load_dotenv()

client = genai.client(
    api_key=os.getenv("GEMINI_API_KEY")
)

def generate_response(prompt: str) -> str:
    
    pass 
