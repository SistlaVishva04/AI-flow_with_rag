import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REQUIRED_IGNORES = {
    "backend": {".env", ".env.*", "venv/", "__pycache__/", "chroma_db/", ".git/"},
    "frontend": {".env", ".env.*", "node_modules/", "dist/", ".git/"},
}

REQUIRED_BUILD_INPUTS = {
    "backend": {"Dockerfile", "requirements.txt", "main.py", "routers/", "services/"},
    "frontend": {"Dockerfile", "package.json", "package-lock.json", "src/"},
}


class DockerIgnoreTests(unittest.TestCase):
    def test_each_build_context_excludes_sensitive_and_local_artifacts(self):
        repository = Path(__file__).resolve().parents[2]

        for context, expected_rules in REQUIRED_IGNORES.items():
            ignore_file = repository / context / ".dockerignore"
            self.assertTrue(ignore_file.is_file(), f"{ignore_file} is required")
            rules = {
                line.strip()
                for line in ignore_file.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            }
            self.assertTrue(expected_rules.issubset(rules))


    def test_nested_private_files_are_excluded_in_both_contexts(self):
        repository = Path(__file__).resolve().parents[2]
        for context in REQUIRED_IGNORES:
            with self.subTest(context=context):
                rules = (repository / context / ".dockerignore").read_text().splitlines()
                for pattern in ("**/.env", "**/.env.*", "**/.git", "**/*.key",
                                "**/.npmrc", "**/*.sqlite*", "**/chroma_db"):
                    self.assertIn(pattern, rules)

    def test_ignore_rules_preserve_required_build_inputs(self):
        repository = Path(__file__).resolve().parents[2]

        for context, required_inputs in REQUIRED_BUILD_INPUTS.items():
            ignore_file = repository / context / ".dockerignore"
            self.assertTrue(ignore_file.is_file(), f"{ignore_file} is required")
            rules = set(ignore_file.read_text(encoding="utf-8").splitlines())
            self.assertTrue(required_inputs.isdisjoint(rules))


    @unittest.skipUnless(os.environ.get("TEST_DOCKER_CONTEXT") == "1",
                         "set TEST_DOCKER_CONTEXT=1 with Docker running")
    def test_docker_copies_only_expected_fixture_files(self):
        repository = Path(__file__).resolve().parents[2]
        excluded = (".env", "nested/.env.local", "nested/tls.key", ".git/config",
                    "nested/.npmrc", "nested/state.sqlite-wal", "chroma_db/index",
                    ".venv/bin/python", "node_modules/sample/index.js")
        for context, inputs in REQUIRED_BUILD_INPUTS.items():
            with self.subTest(context=context), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp, "context")
                source.mkdir()
                shutil.copy(repository / context / ".dockerignore", source)
                kept = {name + "fixture" if name.endswith("/") else name for name in inputs}
                for name in (*excluded, *kept):
                    path = source / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("synthetic fixture")
                output = Path(tmp, "output")
                subprocess.run(
                    ["docker", "buildx", "build", "--network=none", "--file", "-",
                     "--output", "type=local,dest=" + str(output), str(source)],
                    input="FROM scratch\nCOPY . /fixture/\n", text=True, check=True,
                )
                fixture = output / "fixture"
                for name in excluded:
                    self.assertFalse((fixture / name).exists(), name)
                for name in kept:
                    self.assertTrue((fixture / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
