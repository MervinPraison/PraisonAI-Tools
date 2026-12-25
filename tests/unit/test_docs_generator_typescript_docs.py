"""TypeScript module comments must become pages that Mintlify can parse."""

from praisonai_tools.docs_generator import generator as generator_mod


def module_doc(comment):
    return generator_mod.TypeScriptDocParser(None)._extract_module_doc(comment)


def lines_outside_fences(text):
    fenced = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            yield line
    assert not fenced, "unclosed code fence"


def test_example_body_becomes_a_code_block():
    doc = module_doc(
        "/**\n * Goal module.\n *\n * Python parity: goal/__init__.py.\n *\n"
        " * @example\n * import { Goal } from 'praisonai/goal';\n *\n"
        " * const goal = new Goal({ a: 1 });\n */\nexport {};\n"
    )
    assert doc == (
        "Goal module.\n\nPython parity: goal/__init__.py.\n\n"
        "```typescript\nimport { Goal } from 'praisonai/goal';\n\n"
        "const goal = new Goal({ a: 1 });\n```"
    )
    assert generator_mod.escape_mdx(doc) == doc
    assert generator_mod.sanitize_description(doc) == "Goal module."


def test_fence_in_comment_is_not_moved_into_a_bullet():
    doc = module_doc(
        "/**\n * Harness.\n *\n * ```ts\n * import { x } from 'y';\n * @decorator\n * ```\n */\n"
    )
    assert doc == "Harness.\n\n```ts\nimport { x } from 'y';\n@decorator\n```"


def test_fenced_example_keeps_one_fence_and_its_title():
    doc = module_doc(
        "/**\n * MCP.\n *\n * @example Using a client\n * ```typescript\n * const a = 1;\n * ```\n"
        " * @internal\n */\n"
    )
    assert doc == "MCP.\n\nUsing a client\n\n```typescript\nconst a = 1;\n```"


def test_inline_at_sign_and_link_keep_the_rest_of_the_line():
    doc = module_doc("/**\n * URL postgres://user:pass@host/my works.\n * See {@link Bot} for more.\n */\n")
    assert doc == "URL postgres://user:pass@host/my works.\nSee `Bot` for more."


def test_single_line_and_missing_comment():
    assert module_doc("/** One line. */\nexport {};") == "One line."
    assert module_doc("export {};") == ""


def test_leading_import_or_export_is_not_javascript():
    text = "Usage\nimport { a } from 'b';\nexport the data\nimportant `import x`\n```\nimport c\n```"
    escaped = generator_mod.escape_mdx(text)
    assert not [line for line in lines_outside_fences(escaped) if line.startswith(("import ", "export "))]
    assert "&#105;mport &#123; a &#125;" in escaped and "&#101;xport the data" in escaped
    assert "important `import x`" in escaped and "```\nimport c\n```" in escaped


def test_attribute_line_of_a_tag_is_not_escaped():
    text = "<Card\nimport='x'\nexport\n>\nText\n</Card>"
    assert generator_mod.escape_mdx(text) == text


def test_only_the_leading_comment_is_used():
    assert module_doc("/** Module. */\nexport {};\n/** Class. */\nclass A {}") == "Module."
    assert module_doc("import a from 'a';\n/** Class. */\nclass A {}") == ""


def test_two_examples_and_a_nested_list_are_kept():
    doc = module_doc(
        "/**\n * M.\n * - a\n *   - b\n * @example\n * one();\n * @example\n * two();\n *   @see x\n */"
    )
    assert doc == "M.\n- a\n  - b\n\n```typescript\none();\n```\n\n```typescript\ntwo();\n```"


def test_comment_without_a_gutter_keeps_bold_text_and_indentation():
    assert module_doc("/**\n**Bold** text.\n@example\nif (x) {\n  y();\n}\n*/") == (
        "**Bold** text.\n\n```typescript\nif (x) {\n  y();\n}\n```"
    )


def test_package_name_at_the_start_of_a_line_is_text():
    assert module_doc("/**\n * Uses\n * @ai-sdk/openai here.\n */") == "Uses\n@ai-sdk/openai here."


def test_module_page_is_escaped():
    info = generator_mod.ModuleInfo(
        name="goal", short_name="goal", docstring="Goal.\nimport { a } from 'b';", package="typescript"
    )
    page = generator_mod.MDXGenerator(None, "typescript", {})._render_module_granular(info)
    assert "&#105;mport &#123; a &#125;" in page
