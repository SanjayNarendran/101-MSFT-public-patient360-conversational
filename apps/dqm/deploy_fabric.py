"""Deploy Digital Quality Measures or its shared Copilot relay. See ../rcm/FABRIC_DEPLOY.md."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rcm.deploy_fabric import main  # noqa: E402


if __name__ == "__main__":
    main("dqm")
