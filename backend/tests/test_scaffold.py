import ast
import json
import pathlib
import tomllib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]


class ScaffoldTests(unittest.TestCase):
    def test_required_project_files_exist(self) -> None:
        paths = [
            ".github/copilot-instructions.md",
            "README.md",
            "docs/architecture.md",
            "docs/roadmap.md",
            "docs/sources-policy.md",
            "backend/app/main.py",
            "backend/Dockerfile",
            "backend/requirements.txt",
            "frontend/README.md",
            "data/raw/.gitkeep",
            "data/processed/.gitkeep",
            "data/chunks/.gitkeep",
            "data/evaluation/.gitkeep",
            "notebooks/00_environment_check.ipynb",
            "notebooks/01_document_ingestion.ipynb",
            "notebooks/02_chunking.ipynb",
            "notebooks/03_embeddings.ipynb",
            "notebooks/04_vector_index.ipynb",
            "notebooks/05_retrieval_evaluation.ipynb",
            "notebooks/06_rag_pipeline.ipynb",
            "notebooks/sirah_llm_inference.ipynb",
            "scripts/prepare_data.py",
            "scripts/export_corpus.py",
            "configs/settings.yaml",
            ".env.example",
            ".gitignore",
            "pyproject.toml",
            "requirements.txt",
            "docker-compose.yml",
            "Makefile",
        ]
        missing = [path for path in paths if not (ROOT / path).is_file()]
        self.assertEqual(missing, [])

    def test_python_project_configuration_is_valid(self) -> None:
        with (ROOT / "pyproject.toml").open("rb") as config:
            project = tomllib.load(config)
        self.assertEqual(project["project"]["name"], "seerah-rag")
        self.assertEqual(
            project["project"]["dependencies"],
            [
                "jsonschema>=4.18,<5",
                "PyYAML>=6,<7",
                "pypdf>=5,<7",
                "qdrant-client>=1.12,<2",
                "fastapi>=0.115,<1",
                "uvicorn>=0.30,<1",
                "httpx>=0.27,<1",
                "fpdf2>=2.8.2,<3",
                "uharfbuzz>=0.43,<1",
            ],
        )

    def test_notebooks_are_valid_and_phase2_examples_compile(self) -> None:
        notebooks = sorted((ROOT / "notebooks").glob("*.ipynb"))
        self.assertEqual(len(notebooks), 8)
        phase2_notebooks = {
            "01_document_ingestion.ipynb",
            "02_chunking.ipynb",
            "03_embeddings.ipynb",
            "04_vector_index.ipynb",
        }
        for notebook in notebooks:
            with self.subTest(notebook=notebook.name):
                content = json.loads(notebook.read_text(encoding="utf-8"))
                self.assertEqual(content["nbformat"], 4)
                self.assertIsInstance(content["cells"], list)
                code_cells = [
                    cell for cell in content["cells"] if cell["cell_type"] == "code"
                ]
                if notebook.name in phase2_notebooks:
                    self.assertTrue(code_cells)
                for cell in code_cells:
                    compile("".join(cell["source"]), str(notebook), "exec")

    def test_placeholder_scripts_are_valid_python(self) -> None:
        for script in (ROOT / "scripts").glob("*.py"):
            with self.subTest(script=script.name):
                ast.parse(script.read_text(encoding="utf-8"), filename=str(script))

    def test_copilot_guidance_covers_phase_and_source_requirements(self) -> None:
        instructions = (ROOT / ".github/copilot-instructions.md").read_text(
            encoding="utf-8"
        ).lower()
        for topic in (
            "phase-based development workflow",
            "google colab",
            "google drive",
            "citation",
            "security",
        ):
            with self.subTest(topic=topic):
                self.assertIn(topic, instructions)


if __name__ == "__main__":
    unittest.main()
