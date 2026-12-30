# PraisonAI Docs Generator

A powerful documentation generator for PraisonAI SDK reference documentation.

## Installation

```bash
pip install praisonai-tools
```

## Quick Start

### Generate Rust SDK Documentation (Standalone)

The Rust documentation generator works without dependencies:

```bash
# Direct execution (recommended for Rust)
cd praisonai_tools/docs_generator
python3 __main__.py --package rust --source-root /path/to/PraisonAI --docs-root /path/to/PraisonAIDocs

# Or use the standalone script
python3 generate_rust_docs.py --rust-path /path/to/PraisonAI/src/praisonai-rust --docs-root /path/to/PraisonAIDocs

# Dry run
python3 __main__.py --package rust --source-root /path/to/PraisonAI --dry-run
```

### Generate All SDK Documentation

For Python/TypeScript docs, install the full package first:

```bash
pip install praisonaiagents
python -m praisonai_tools.docs_generator --package all --source-root /path/to/PraisonAI --docs-root /path/to/PraisonAIDocs
```

### Using CLI

```bash
# Read the source and write the pages under the current directory
praisonai-tools docs-generate

# Name both checkouts
praisonai-tools docs-generate --source-root /path/to/PraisonAI --docs-root /path/to/PraisonAIDocs
```

### Direct Script Execution

```bash
python generator.py --layout granular --source-root /path/to/PraisonAI --docs-root /path/to/PraisonAIDocs
```

## Options

| Option | Description | Default |
|--------|-------------|---------|
| `--layout` | Documentation layout: `legacy` or `granular` | `granular` |
| `--package` | Package to generate: `praisonaiagents`, `praisonai`, `typescript`, `rust`, `all` | `all` |
| `--docs-root` | Root directory of the documentation repository | Current directory |
| `--source-root` | Root of the PraisonAI source checkout | Current directory |
| `--dry-run` | Show what would be generated without writing files | `false` |

## Layouts

### Legacy Layout
- Single page per module
- Classes and functions inline

### Granular Layout (Recommended)
- Separate pages for each class and function
- Module hub pages with links to components
- Better navigation and searchability

## Features

- **Dynamic lazy-loading support**: Captures `_LAZY_IMPORTS`, `_LAZY_GROUPS`, `TOOL_MAPPINGS`
- **Recursive scanning**: Scans all `__init__.py` files in package tree
- **MDX output**: Mintlify-compatible MDX format
- **Navigation generation**: Auto-updates the group `Reference` in the tab `SDK Reference` (or `SDK`) of `docs.json`, and says why when it cannot
- **Exit code**: 1 if the source of a requested package was not found or one of its Python or TypeScript modules could not be parsed. Everything else is still written
- **Icon support**: Maps modules to Font Awesome icons
- **Multi-language support**: Python, TypeScript, and Rust

## Supported Packages

- `praisonaiagents` (Python Core SDK)
- `praisonai` (Python Wrapper)
- TypeScript SDK (`praisonai-ts`)
- **Rust SDK** (`praisonai-rust`) - Agent, Tools, Workflows, Memory, LLM

## Output Structure

```
docs/sdk/reference/
├── praisonaiagents/
│   ├── modules/      # Module hub pages
│   ├── classes/      # Class pages
│   └── functions/    # Function pages
├── praisonai/
│   └── ...
├── typescript/
│   └── ...
└── rust/
    ├── modules/      # praisonai.agent, praisonai.tools, etc.
    ├── classes/      # Agent, ToolRegistry, AgentTeam, etc.
    └── functions/    # Standalone functions
```
