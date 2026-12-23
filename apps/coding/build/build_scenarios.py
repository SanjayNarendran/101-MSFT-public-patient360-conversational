"""Generate the simulated chart, claim and challenge files locally after the reference build."""
from pathlib import Path
import subprocess
import sys


def main() -> None:
    source = Path(__file__).resolve().parents[1] / "scenarios"
    for script, *args in [
        ("schemas.py",),
        ("author_challenge.py", "--refs"),
        ("extract_reference.py",),
        ("author_cases.py",),
        ("author_challenge.py",),
        ("code_index.py",),
    ]:
        subprocess.run([sys.executable, str(source / script), *args], check=True)
    rules = source.parent / "web" / "src" / "views" / "rules"
    subprocess.run([sys.executable, str(rules / "make_data.py"), "weights"], check=True)


if __name__ == "__main__":
    main()
