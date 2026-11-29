#!/usr/bin/env python3
"""Run an isolated synthetic E2E instance; --test runs Playwright then shuts it down."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
PYTHON = BACKEND / ".venv/bin/python"
FIXTURE = BACKEND / "tests/fixtures/chapters/e2e_checker"


def port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def seed(database: Path) -> dict[str, str]:
    sys.path.insert(0, str(BACKEND))
    from app.config import Settings
    from app.db.base import make_engine, make_session_factory
    from app.db.repositories import Repositories
    from app.services.auth_service import PasswordHasher
    from app.services.prompts import PromptLibrary
    from scripts.seed import install_chapter
    from scripts.chapter_files import load_chapter_files

    settings = Settings(database_url=f"sqlite:///{database}", session_secret="e2e-only-secret-1234567890", _env_file=None)
    engine = make_engine(settings.database_url)
    repos = Repositories.from_factory(make_session_factory(engine))
    legacy = {"kind": "tool", "name": "display_board", "arguments": {"card": {
        "kind": "check_question", "question": "Alte Auswahl?", "options": [
            {"id": "A", "text": "Eins"}, {"id": "B", "text": "Zwei"}],
        "correct_option_id": "B", "feedback": "Altes Feedback"}}}
    password = PasswordHasher(8192, 1, 1).hash("test-password-123")
    email = "student@example.com"
    user = repos.users.create(email, "Test", password, locale="de")
    course, chapter = install_chapter(repos, PromptLibrary(settings.prompts_dir), settings, user_id=user.id,
                                      directory=FIXTURE, course_name="Mathematik Test", language="de")
    second = repos.chapters.create(course, (FIXTURE / "pack.md").read_text(encoding="utf-8"), settings.max_chapters_per_course)
    content = load_chapter_files(FIXTURE, "mathematics", PromptLibrary(settings.prompts_dir), second.id, settings.pack_max_chars, "de")
    repos.chapters.adopt_content(second.id, content)
    row = repos.chapters.first_of(course)
    discussion = repos.conversations.start(user.id, chapter, row.content_version, mode="discussion")
    repos.conversations.append(discussion.id, [legacy], expected_count=0, max_entries=400, max_chars=200000, cards=1)
    engine.dispose()
    return {"email": email, "course": course, "chapter": chapter, "second": second.id}


def wait_ready(url: str, processes: list[subprocess.Popen]) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise RuntimeError("E2E server exited before becoming ready")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.2)
    raise TimeoutError(f"Server not ready: {url}")


def _stop(_signal: int, _frame: object) -> None:
    raise KeyboardInterrupt


def main() -> int:
    signal.signal(signal.SIGTERM, _stop)
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    args, test_args = parser.parse_known_args()
    with tempfile.TemporaryDirectory(prefix="celestin-e2e-") as temp:
        database = Path(temp) / "synthetic.sqlite"
        stub_port, backend_port, frontend_port = port(), port(), port()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OPENAI_", "AI_", "TUTOR_", "AUTHORING_", "TRANSCRIPTION_", "VOICE_", "DATABASE_", "SECRETS_", "SESSION_"))}
        env.update({"DATABASE_URL": f"sqlite:///{database}", "SESSION_SECRET": "e2e-only-secret-1234567890",
                    "COOKIE_SECURE": "false", "OPENAI_API_KEY": "stub", "OPENAI_BASE_URL": f"http://127.0.0.1:{stub_port}/v1",
                    "AI_API_STYLE": "chat", "OPENAI_MODEL": "stub", "BACKEND_URL": f"http://127.0.0.1:{backend_port}",
                    "CELESTIN_I18N_GENERATE": "0", "PYTHONPATH": str(BACKEND), "PYTHONDONTWRITEBYTECODE": "1"})
        env["SECRETS_DIR"] = str(Path(temp) / "secrets")
        env["PROMPTS_DIR"] = str(BACKEND / "prompts")
        for role in ("TUTOR", "AUTHORING", "TRANSCRIPTION", "VOICE"):
            env[f"{role}_BASE_URL"] = env["OPENAI_BASE_URL"]
            env[f"{role}_API_KEY"] = "stub"
            env[f"{role}_API_STYLE"] = "chat"
        subprocess.run([str(PYTHON), "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
        account = seed(database)
        env.update({"E2E_URL": f"http://127.0.0.1:{frontend_port}", "E2E_ACCOUNT": json.dumps(account)})
        subprocess.run(["npm", "run", "i18n"], cwd=FRONTEND, env=env, check=True)
        commands = [([str(PYTHON), "-m", "uvicorn", "tests.stub_provider.server:app", "--host", "127.0.0.1", "--port", str(stub_port)], BACKEND),
                    ([str(PYTHON), "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "127.0.0.1", "--port", str(backend_port)], BACKEND),
                    (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(frontend_port), "--strictPort"], FRONTEND)]
        processes: list[subprocess.Popen] = []
        try:
            for command, cwd in commands:
                processes.append(subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True))
            wait_ready(env["E2E_URL"] + "/login", processes)
            print(f"E2E ready: {env['E2E_URL']}", flush=True)
            if args.test:
                runner = subprocess.Popen(["npx", "playwright", "test", *test_args], cwd=FRONTEND, env=env,
                                          start_new_session=True)
                processes.append(runner)
                return runner.wait()
            while all(p.poll() is None for p in processes):
                time.sleep(0.5)
            return 1
        except KeyboardInterrupt:
            return 130
        finally:
            for process in reversed(processes):
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            for process in reversed(processes):
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


if __name__ == "__main__":
    sys.exit(main())
