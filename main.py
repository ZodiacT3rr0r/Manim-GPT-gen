# main.py
import os
import sys
import subprocess
from pathlib import Path
from typing import Optional, Tuple

# --- env + client -------------------------------------------------------------
try:
    from dotenv import load_dotenv  # pip install python-dotenv
    load_dotenv()
except Exception:
    # dotenv is optional; we still try os.environ if it's not available
    pass

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    print("ERROR: Please create a .env with OPENAI_API_KEY=YOUR_KEY", file=sys.stderr)
    sys.exit(1)

# Use the official OpenAI client (>= 1.0 style)
# pip package: openai
try:
    from openai import OpenAI
except Exception:
    print("ERROR: Please ensure the 'openai' Python package is available.", file=sys.stderr)
    print("You can let uv handle it automatically on first run.", file=sys.stderr)
    # We don't exit; uv can install when running manim, but we need it now for generation:
    sys.exit(1)

client = OpenAI(api_key=OPENAI_API_KEY)

# --- config -------------------------------------------------------------------
MODEL = "gpt-4.1"  # the model you asked for
OUTPUT_CODE_PATH = Path("output.py")
MAX_ITERATIONS = 5

# Manim CLI settings (uv will resolve deps declared here)
# We'll render a single scene named DoubtSolution and write a predictable mp4
FINAL_MP4_NAME = "doubt_solution.mp4"
MANIM_CMD = [
    "uv", "run",
    # ensure manim + deps; you can pin versions here if you like:
    "--with", "manim>=0.18.1",
    # if you plan to use LaTeX (Tex/MathTex), uncomment the next line after setting up LaTeX:
    # "--with", "manim[latex]>=0.18.1",
    "manim",
    "-q", "l",                    # high quality; change to 'l' for faster dev loops
    "-o", FINAL_MP4_NAME,         # target filename (Manim still uses its media dir; we'll locate the file)
    str(OUTPUT_CODE_PATH),        # the file to render
    "DoubtSolution",              # the scene class name we enforce
]

# --- prompting helpers --------------------------------------------------------
SYSTEM_PROMPT = (
    "You are an expert Manim code generator. "
    "Return ONLY valid Python source code for Manim Community Edition. "
    "Rules:\n"
    "1) Output ONLY code, no backticks, no explanations.\n"
    "2) Include necessary imports from manim.\n"
    "3) Define EXACTLY one top-level Scene named 'DoubtSolution' (subclass of Scene or ThreeDScene).\n"
    "4) The scene must be self-contained and renderable without external assets.\n"
    "5) Use clear animations and on-screen text to visually answer the question.\n"
    "6) Avoid network calls, file IO, or reading environment variables.\n"
    "7) If using LaTeX, fall back to Tex/MathTex gracefully if LaTeX isn't present.\n"
    "8) Avoid overlapping clutter: before introducing a new section, remove old mobjects using FadeOut or self.clear().\n"
    "9) Group related mobjects in a VGroup so they can be faded out together.\n"
    "10) Use scene.wait() briefly after each transition.\n"
    "11) Keep scenes primarily 2D unless 3D is essential.\n"
)


def build_user_prompt(doubt: str, error: Optional[str] = None, prev_code: Optional[str] = None) -> str:
    base = (
        f"Student doubt:\n{doubt.strip()}\n\n"
        "Produce Python code for Manim CE that VISUALLY explains/solves the doubt. "
        "Remember the rules above, especially the single scene named 'DoubtSolution'."
    )
    if error:
        base += (
            "\n\nThe previous attempt failed with this error. "
            "Please FIX the code and return a FULL corrected file (overwrite entirely):\n"
            f"----- ERROR START -----\n{error.strip()}\n----- ERROR END -----\n"
        )
    if prev_code:
        base += (
            "\n\nHere is the previous code you should correct (do not comment on it, just fix and return complete code):\n"
            "----- PREVIOUS CODE START -----\n"
            f"{prev_code}\n"
            "----- PREVIOUS CODE END -----\n"
        )
    return base

def ask_gpt_for_code(doubt: str, error: Optional[str] = None, prev_code: Optional[str] = None) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(doubt, error, prev_code)},
    ]
    resp = client.chat.completions.create(
        model=MODEL,
        messages=messages,
    )
    content = resp.choices[0].message.content or ""
    # Strip accidental code fences or explanations if the model adds them
    cleaned = content.strip()
    if cleaned.startswith("```"):
        # attempt to extract python block if present
        lines = cleaned.splitlines()
        # remove first ```... and last ```
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned

# --- file + run helpers -------------------------------------------------------
def write_output_py(code: str) -> None:
    OUTPUT_CODE_PATH.write_text(code, encoding="utf-8")

def locate_mp4(media_root: Path) -> Optional[Path]:
    # Manim writes to media/videos/<module>/*/*.mp4 by default even with -o
    # Search broadly for the named file
    candidates = list(media_root.rglob(FINAL_MP4_NAME))
    return candidates[0] if candidates else None

def run_manim() -> Tuple[bool, Optional[str], Optional[str], Optional[Path]]:
    """
    Returns: (success, stdout, stderr, mp4_path)
    """
    try:
        proc = subprocess.run(
            MANIM_CMD,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except FileNotFoundError as e:
        return (
            False,
            None,
            "The 'uv' command was not found. Please install uv: https://docs.astral.sh/uv/ "
            "Alternatively, run manim directly if you have it installed.",
            None,
        )

    success = proc.returncode == 0
    stdout, stderr = proc.stdout, proc.stderr

    mp4_path = None
    if success:
        # Try to find the final video file
        media_dir = Path(".") / "media"
        mp4_path = locate_mp4(media_dir)

    return success, stdout, stderr, mp4_path

# --- main loop ----------------------------------------------------------------
def main():
    if sys.stdin.isatty():
        doubt = input("Enter the student's doubt (e.g., 'Explain Pythagoras theorem'): ").strip()
    else:
        doubt = sys.stdin.read().strip()

    if not doubt:
        print("No input provided. Exiting.", file=sys.stderr)
        sys.exit(2)

    last_code = None
    last_error = None

    for attempt in range(1, MAX_ITERATIONS + 1):
        print(f"\n=== Attempt {attempt}/{MAX_ITERATIONS} ===")
        code = ask_gpt_for_code(doubt, error=last_error, prev_code=last_code)
        write_output_py(code)
        last_code = code

        print("Running Manim via uv...")
        success, stdout, stderr, mp4_path = run_manim()

        if success:
            final_path = mp4_path if mp4_path and mp4_path.exists() else Path(FINAL_MP4_NAME)
            print("\n✅ Rendered successfully!")
            print(f"Video: {final_path.resolve()}")
            # Some terminals truncate stdout; offer a short tail for info:
            if stdout:
                print("\n--- manim stdout (tail) ---")
                print("\n".join(stdout.splitlines()[-20:]))
            return

        # If it failed, capture error and iterate
        err_snippet = (stderr or "")[-6000:]  # keep payload modest but useful
        print("\n❌ Manim failed. Sending error back to GPT to fix the code...")
        if stderr:
            print("\n--- manim stderr (tail) ---")
            print("\n".join(stderr.splitlines()[-20:]))
        last_error = err_snippet

    print("\n⚠️ Reached maximum attempts without a successful render.", file=sys.stderr)
    print("Please inspect output.py and the error logs above for manual fixes.", file=sys.stderr)

if __name__ == "__main__":
    main()
