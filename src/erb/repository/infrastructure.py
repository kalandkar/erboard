from pathlib import Path

INFRASTRUCTURE_NAMES = {
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
    "terraform.tf",
    "main.tf",
    "kustomization.yaml",
    "kustomization.yml",
}


CI_PATH_MARKERS = (
    ".github/workflows/",
    ".gitlab-ci.yml",
    "Jenkinsfile",
    ".circleci/",
    "azure-pipelines.yml",
)


def detect_infrastructure(files: list[str]) -> list[str]:
    infrastructure: list[str] = []

    for filename in files:
        basename = Path(filename).name

        if basename in INFRASTRUCTURE_NAMES:
            infrastructure.append(filename)

    return sorted(infrastructure)


def detect_ci(files: list[str]) -> list[str]:
    return sorted(
        filename
        for filename in files
        if filename == ".gitlab-ci.yml"
        or filename == "Jenkinsfile"
        or filename == "azure-pipelines.yml"
        or filename.startswith(CI_PATH_MARKERS)
    )
