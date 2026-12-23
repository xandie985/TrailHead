"""Upload the app to a Hugging Face Space. Reads HF_TOKEN and HF_SPACE from the environment."""

import os

from huggingface_hub import HfApi

# Only what the Space needs at runtime. README.md carries the Space metadata.
ALLOW = ["app.py", "README.md", "LICENSE", "requirements.txt", "trailhead/**", "docs/images/**"]
IGNORE = ["**/__pycache__/**", "*.pyc"]


def main() -> None:
    space = os.environ["HF_SPACE"]
    commit = HfApi(token=os.environ["HF_TOKEN"]).upload_folder(
        repo_id=space,
        repo_type="space",
        folder_path=".",
        allow_patterns=ALLOW,
        ignore_patterns=IGNORE,
        # Clear files from earlier versions, so the Space always matches this repo.
        delete_patterns=["*"],
        commit_message=f"Deploy {os.environ.get('GITHUB_SHA', 'local')[:7]}",
    )
    print(commit.commit_url)


if __name__ == "__main__":
    main()
