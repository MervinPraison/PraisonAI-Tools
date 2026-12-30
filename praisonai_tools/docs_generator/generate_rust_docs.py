#!/usr/bin/env python3
"""
Standalone Rust SDK documentation generator.
This can be run without the praisonaiagents dependency.
"""

import sys
import argparse
from pathlib import Path

try:
    from .generator import ReferenceDocsGenerator
except ImportError:
    # Run as a script. The Rust parser needs the generator in a package, and
    # `praisonai_tools` itself would need praisonaiagents.
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from docs_generator.generator import ReferenceDocsGenerator


def main():
    parser = argparse.ArgumentParser(description="Generate Rust SDK documentation")
    parser.add_argument("--rust-path", default="src/praisonai-rust",
                        help="Path to Rust SDK workspace")
    parser.add_argument("--docs-root", default=".",
                        help="Root directory of documentation (default: current directory)")
    parser.add_argument("--dry-run", action="store_true", help="Don't write files")
    args = parser.parse_args()
    
    rust_path = Path(args.rust_path)
    if not (rust_path / "Cargo.toml").exists():
        print(f"Error: Rust workspace not found: {rust_path}")
        print("Hint: pass --rust-path pointing at the praisonai-rust workspace.")
        return 1

    generator = ReferenceDocsGenerator(docs_root=args.docs_root)
    generator.paths["rust"]["source"] = rust_path
    ok = generator.generate_package("rust", dry_run=args.dry_run, delete_orphans=False)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main() or 0)
