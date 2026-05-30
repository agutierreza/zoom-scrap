# Poetry Setup Guide for VS Code

To ensure VS Code automatically detects your Poetry environment and to avoid installation errors for script-only projects, follow these steps:

> [!NOTE]
> In a fresh project directory, you will not have a `pyproject.toml` file yet. You must first initialise the project using `poetry init` before running environment commands.

## 1. Create Local Virtual Environment
VS Code picks up environments best when they are in a `.venv` folder inside your project.

**Command:**
```bash
poetry config virtualenvs.in-project true
```
*Run this once per project (or add `--local`), or run it globally to apply to all future projects.*

## 2. Disable Package Mode (For Scripts/Notebooks)
If you are writing scripts or notebooks (data science) and not building a distributeable Python package (library), you should disable package mode to avoid "package not found" errors.

**Edit `pyproject.toml`:**
Add `package-mode = false` under `[tool.poetry]`:

```toml
[tool.poetry]
name = "my-project"
version = "0.1.0"
package-mode = false  # <--- ADD THIS
```

## 3. Install Dependencies
Now, when you install dependencies, Poetry will create a `.venv` directory in your project folder.

```bash
poetry install
```

## Summary for New Projects
1. `poetry init`
2. `poetry config virtualenvs.in-project true`
3. Edit `pyproject.toml`: add `package-mode = false`
4. `poetry add pandas numpy ipykernel` (or whatever you need)
