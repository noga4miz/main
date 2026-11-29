"""Regression tests for the Plan2Code converter."""

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plan2code" / "src"))

import converter  # noqa: E402

SAMPLE_PLAN = """# Test plan: sample flow

1. Open the phone list page.
2. Search for "Aster".
3. Confirm only Aster phones are shown.
4. Check the "Compare" checkbox on the "Aster P1" card and on the
   "Aster P1 Pro" card.
5. Click "Compare selected".
6. Confirm the compare page shows a table with both phones and their prices.
7. Go back to the phone list and open "Aster P1" details.
8. Click "Add to cart".
9. Confirm the checkout page shows "Aster P1" and a total to pay equal to
   its price.
"""


def test_extract_title_reads_the_first_heading_and_strips_the_test_plan_label():
    assert converter.extract_title(SAMPLE_PLAN) == "sample flow"


def test_extract_title_falls_back_when_no_heading():
    assert converter.extract_title("1. Do a thing.\n") == "Untitled test plan"


def test_extract_steps_reads_numbered_lines_in_order():
    steps = converter.extract_steps(SAMPLE_PLAN)
    assert steps == [
        "Open the phone list page.",
        'Search for "Aster".',
        "Confirm only Aster phones are shown.",
        'Check the "Compare" checkbox on the "Aster P1" card and on the "Aster P1 Pro" card.',
        'Click "Compare selected".',
        "Confirm the compare page shows a table with both phones and their prices.",
        'Go back to the phone list and open "Aster P1" details.',
        'Click "Add to cart".',
        'Confirm the checkout page shows "Aster P1" and a total to pay equal to its price.',
    ]


def test_slugify_produces_a_safe_python_identifier_suffix():
    assert converter.slugify("Test plan: sample flow!") == "test_plan_sample_flow"


def test_render_test_file_renders_unrecognized_steps_as_placeholders():
    steps = ["Step one.", "Step two."]
    output = converter.render_test_file("My Flow", steps, "test-plans/my_flow.md")
    assert "def test_my_flow(page, base_url, ui_run_dir, ui_browser_config):" in output
    assert "TODO(plan2code): step 1: Step one." in output
    assert "TODO(plan2code): step 2: Step two." in output
    assert "pytest.fail(" in output
    assert "    pass" not in output
    compile(output, "<generated>", "exec")


def test_render_test_file_with_no_steps_still_produces_valid_python():
    output = converter.render_test_file("Empty Flow", [], "x.md")
    assert "TODO(plan2code): no numbered steps were found" in output
    assert "pytest.fail(" in output
    compile(output, "<generated>", "exec")


def test_generated_ui_test_is_a_short_wrapper_around_shared_automation():
    sample_path = ROOT / "qa-team" / "ui-tests" / "test-plans" / "browse_compare_checkout.md"
    text = sample_path.read_text(encoding="utf-8")
    output = converter.convert(text, source_path=str(sample_path))
    module = ast.parse(output)
    test_function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    )
    body_start = test_function.body[0].lineno
    body_end = test_function.body[-1].end_lineno
    executable_lines = [
        line for line in output.splitlines()[body_start - 1:body_end]
        if line.strip() and not line.lstrip().startswith("#")
    ]

    assert "from ui_automation import UiAutomation" in output
    assert "def test_browse_compare_and_view_checkout_total(" in output
    assert len(executable_lines) <= 10
    assert "automation.browse_compare_checkout(" in output
    assert "search_term='Aster'" in output
    assert "expected_results=((" in output
    assert "checkout_phone='Aster P1'" in output
    assert "expected_total='$499'" in output
    assert "TODO(plan2code)" not in output
    assert "page.goto(" not in output
    assert ".click(" not in output
    assert ".fill(" not in output
    assert ".check(" not in output
    compile(output, "<generated>", "exec")


def test_unsupported_steps_fail_explicitly_instead_of_passing():
    output = converter.convert("# Test plan: unsupported\n\n1. Do something unknown.\n")

    assert "import pytest" in output
    assert "TODO(plan2code): step 1: Do something unknown." in output
    assert "    pass" not in output
    compile(output, "<generated>", "exec")


def test_sample_plan_parameters_cover_every_scenario_entity():
    output = converter.convert(SAMPLE_PLAN)

    assert "TODO(plan2code)" not in output
    assert "UiAutomation(page, base_url, ui_run_dir, browser_config=ui_browser_config)" in output
    assert "('phone-card-aster-p1', 'Aster P1', '$499')" in output
    assert "('phone-card-aster-p1-pro', 'Aster P1 Pro', '$799')" in output
