#!/usr/bin/env python3
"""Write the reference pages of one Python package in the form of the published reference.

`praisonai docs generate` starts this script. The pages come from
praisonai_tools/docs_generator/generator.py, which needs only the standard library.

Usage:
    python generate-sdk-docs.py --package /path/to/PraisonAI/src/praisonai-agents/praisonaiagents \\
        --output /path/to/PraisonAIDocs/docs/sdk/reference/praisonaiagents --update-nav
    python generate-sdk-docs.py --dry-run

Without --package and --output both are looked for under the current directory.
--update-nav changes the docs.json in the nearest folder above the output folder.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "praisonai_tools"))
from docs_generator.generator import ReferenceDocsGenerator  # noqa: E402


def docs_root(output: Path) -> Path:
    """The nearest folder above ``output`` with a docs.json, or ``output`` itself."""
    for folder in output.parents:
        if (folder / "docs.json").exists():
            # The generator looks for docs/docs.json from the folder above.
            return folder.parent if folder.name == "docs" else folder
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate SDK documentation")
    parser.add_argument("--package", type=Path, default=Path("src/praisonai-agents/praisonaiagents"))
    parser.add_argument("--output", type=Path, default=Path("docs/sdk/reference/praisonaiagents"))
    parser.add_argument("--dry-run", action="store_true", help="Show the pages without writing them")
    parser.add_argument("--module", help="Only the modules with this text in their name")
    parser.add_argument("--update-nav", action="store_true", help="Update docs.json navigation")
    parser.add_argument("--force", action="store_true", help="Accepted for `praisonai docs generate`; pages are always written")
    args = parser.parse_args()

    package, output = args.package.resolve(), args.output.resolve()
    generator = ReferenceDocsGenerator(docs_root=str(docs_root(output)))
    name = package.name if package.name in ("praisonaiagents", "praisonai") else "praisonaiagents"
    generator.paths[name].update(source=package, output=output, import_prefix=package.name)
    if not generator.generate_package(name, dry_run=args.dry_run, module=args.module, update_nav=args.update_nav):
        return 1
    return 1 if args.update_nav and not args.dry_run and not generator.nav_updated else 0


if __name__ == "__main__":
    sys.exit(main())
