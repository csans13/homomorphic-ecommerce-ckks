import sys
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

REPO_ROOT = BACKEND_DIR.parent
DOCS_DIR = REPO_ROOT / "docs" / "api"

APPS = {
    "openapi.yaml": (
        "app.server.main:app",
        "http://localhost:8000",
        "Local Store Server",
    ),
    "client.openapi.yaml": (
        "app.client.main:app",
        "http://localhost:8001",
        "Local Client Crypto Service",
    ),
}

# export OpenAPI schema dari aplikasi FastAPI ke file doc
def export(filename: str, module_path: str, server_url: str, server_desc: str) -> Path:
    module_name, attr = module_path.split(":", 1)
    module = __import__(module_name, fromlist=[attr])
    app = getattr(module, attr)

    schema = app.openapi()
    schema["servers"] = [{"url": server_url, "description": server_desc}]

    out = DOCS_DIR / filename
    out.write_text(
        yaml.safe_dump(schema, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    return out

def main() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    for filename, (module_path, url, desc) in APPS.items():
        export(filename, module_path, url, desc)


if __name__ == "__main__":
    main()
