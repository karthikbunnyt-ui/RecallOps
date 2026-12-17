"""llm.py - talks to Groq. Retries on errors and parses JSON replies."""
import json
import os
import ssl
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv
from groq import Groq, APIConnectionError, RateLimitError, InternalServerError

load_dotenv(Path(__file__).with_name('.env'))

MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
def ask_llm(system_prompt, user_message, retries=2):
    last_error = None
    for attempt in range(retries):
        try:
            # Trust the OS certificate store, matching Python's HTTPS client.
            # Certificate and hostname verification remain enabled.
            transport = httpx.Client(verify=ssl.create_default_context(), timeout=30)
            with Groq(api_key=os.environ['GROQ_API_KEY'], timeout=30, max_retries=0,
                      http_client=transport) as client:
                response = client.chat.completions.create(
                    model=MODEL,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.2,
                    response_format={'type': 'json_object'},
                    max_completion_tokens=2500,
                )
            return response.choices[0].message.content or ""
        except KeyError:
            raise RuntimeError("GROQ_API_KEY is not set.")
        except (APIConnectionError, RateLimitError, InternalServerError) as e:
            last_error = e
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
        except Exception as e:
            status = getattr(e, 'status_code', None)
            raise RuntimeError(f'Groq request failed ({type(e).__name__}, status {status or "unknown"}). Check the key and model access.') from None
    raise RuntimeError(f'Groq unavailable after {retries} attempts ({type(last_error).__name__}). Please retry.')


def parse_json(text):
    try:
        data = json.loads(text[text.index("{"): text.rindex("}") + 1])
        return data if isinstance(data, dict) else None
    except (ValueError, AttributeError):
        return None


def ask_json(system_prompt, user_message):
    """Ask for a JSON object. If the reply is not valid JSON, ask once more."""
    data = parse_json(ask_llm(system_prompt, user_message))
    if data is None:
        retry_prompt = system_prompt + "\nIMPORTANT: reply with ONLY a valid JSON object and nothing else."
        data = parse_json(ask_llm(retry_prompt, user_message))
    if data is None:
        raise RuntimeError("The model did not return valid JSON.")
    return data
