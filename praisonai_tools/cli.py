"""
Unified CLI for PraisonAI Tools.
"""

import argparse
import sys
from importlib import import_module

def main():
    if len(sys.argv) < 2:
        print("PraisonAI Developer Tools CLI")
        print("\nUsage: praisonai-tools [tool] [args]")
        print("\nAvailable tools:")
        print("  list             List the available tool catalogue")
        print("  docs-generate    Generate SDK reference documentation")
        print("  video            AI-powered video editing tools")
        print("  fcp              Final Cut Pro automation tools")
        return 1
    
    tool = sys.argv[1]
    tool_args = sys.argv[2:]
    
    if tool == "list":
        parser = argparse.ArgumentParser(prog="praisonai-tools list")
        parser.add_argument("--extras", action="store_true",
                            help="Only show tools that require optional-dependency extras")
        parser.add_argument("--env", action="store_true",
                            help="Show the names of the environment variables each tool reads "
                                 "(some are optional or alternatives)")
        args = parser.parse_args(tool_args)
        from .catalogue import list_tools
        entries = list_tools()
        if args.extras:
            entries = [e for e in entries if e.extras]
        width = max((len(e.name) for e in entries), default=0)
        for entry in entries:
            extras = f"  [extras: {', '.join(entry.extras)}]" if entry.extras else ""
            env = f"  [env: {', '.join(entry.env_vars)}]" if args.env and entry.env_vars else ""
            print(f"{entry.name.ljust(width)}  {entry.summary}{extras}{env}")
        print(f"\n{len(entries)} tools")
        return 0

    elif tool == "docs-generate":
        from .docs_generator import __main__ as dg_main

        sys.argv = [f"{sys.argv[0]} docs-generate", *tool_args]
        return dg_main.main()
        
    elif tool == "video":
        try:
            video_main = import_module(".video.__main__", package="praisonai_tools").main
            sys.argv = [f"{sys.argv[0]} video"] + tool_args
            return video_main()
        except ImportError as e:
            print(f"Error: Video tool not available. {e}")
            return 1
            
    elif tool == "fcp":
        try:
            fcp_main = import_module(".fcp_tool.cli", package="praisonai_tools").main
            return fcp_main(tool_args)
        except ImportError as e:
            print(f"Error: FCP tool not available. {e}")
            return 1
    else:
        print(f"Unknown tool: {tool}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
