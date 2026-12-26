import os

from dotenv import load_dotenv

load_dotenv()

APP_NAME = "Τσο και Law"

try:
    usr = os.getlogin()
    ENV = "DEV"
except OSError:
    ENV = "PROD"

# Set DISABLE_PASSWORD=true in .env to skip the password locally (always ignored in PROD)
DISABLE_PASSWORD = ENV == "DEV" and os.getenv("DISABLE_PASSWORD", "").strip().lower() in (
    "1",
    "true",
)

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
MQM_MAX_OUTPUT_TOKENS = 4_000  # cap on runaway JSON responses
DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant."

MQM_BASE_PROMPT = """\
the major and minor errors in this translation. Note that Major errors refer to actual translation or grammatical errors, and Minor errors refer to smaller imperfections, and purely subjective opinions about the translation.\n
"""

MQM_SOURCE_PREFIX = """Based on the given source, identify """
MQM_TARGET_PREFIX = """Identify """
MQM_REF_PREFIX = """Based on the given reference, identify """
MQM_SOURCE_REF_PREFIX = """Based on the given source and reference, identify """

MQM_SOURCE_TEXT = """{src_lang} source: "{source}"\n\n"""
MQM_TARGET_TEXT = """{tgt_lang} translation: "{translation}"\n\n"""
MQM_REF_TEXT = """{tgt_lang} reference: "{reference}"\n\n"""

MQM_T_PROMPT = MQM_TARGET_PREFIX + MQM_BASE_PROMPT + MQM_TARGET_TEXT
MQM_S_T_PROMPT = MQM_SOURCE_PREFIX + MQM_BASE_PROMPT + MQM_SOURCE_TEXT + MQM_TARGET_TEXT
MQM_R_T_PROMPT = MQM_REF_PREFIX + MQM_BASE_PROMPT + MQM_REF_TEXT + MQM_TARGET_TEXT
MQM_S_R_T_PROMPT = (
    MQM_SOURCE_REF_PREFIX + MQM_BASE_PROMPT + MQM_SOURCE_TEXT + MQM_REF_TEXT + MQM_TARGET_TEXT
)

MQM_PROMPTS = {
    "T": MQM_T_PROMPT,
    "S-T": MQM_S_T_PROMPT,
    "R-T": MQM_R_T_PROMPT,
    "S-R-T": MQM_S_R_T_PROMPT,
}

if __name__ == "__main__":
    from pprint import pprint

    pprint({k: "".join(v.replace("\n", " ")) for k, v in MQM_PROMPTS.items()}, width=120)
