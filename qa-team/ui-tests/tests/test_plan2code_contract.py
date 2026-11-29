"""Contract checks for generated tests using the shared UI helper API."""

import ast
from pathlib import Path


GENERATED_TEST = (
    Path(__file__).resolve().parents[1]
    / "generated"
    / "test_browse_compare_checkout.py"
)


def test_generated_ui_test_is_concise_and_delegates_to_shared_class():
    source = GENERATED_TEST.read_text(encoding="utf-8")
    module = ast.parse(source)
    test = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "test_browse_compare_and_view_checkout_total"
    )
    body_statements = [
        node
        for node in test.body
        if not (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
    ]
    source_lines = source.splitlines()
    executable_lines = {
        line_number
        for statement in body_statements
        for line_number in range(statement.lineno, statement.end_lineno + 1)
        if source_lines[line_number - 1].strip()
        and not source_lines[line_number - 1].lstrip().startswith("#")
    }
    assert len(executable_lines) <= 10

    automation_assignment = next(
        statement
        for statement in body_statements
        if isinstance(statement, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "automation"
            for target in statement.targets
        )
    )
    constructor = automation_assignment.value
    assert isinstance(constructor, ast.Call)
    assert isinstance(constructor.func, ast.Name)
    assert constructor.func.id == "UiAutomation"
    assert len(constructor.args) == 3
    assert all(isinstance(argument, ast.Name) for argument in constructor.args)
    assert [
        argument.id
        for argument in constructor.args
        if isinstance(argument, ast.Name)
    ] == ["page", "base_url", "ui_run_dir"]
    constructor_keywords = {
        keyword.arg: keyword.value for keyword in constructor.keywords
    }
    assert set(constructor_keywords) == {"browser_config"}
    assert isinstance(constructor_keywords["browser_config"], ast.Name)
    assert constructor_keywords["browser_config"].id == "ui_browser_config"

    journey_statement = next(
        statement
        for statement in body_statements
        if isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "browse_compare_checkout"
    )
    journey_call = journey_statement.value
    assert isinstance(journey_call.func.value, ast.Name)
    assert journey_call.func.value.id == "automation"
    assert body_statements.index(automation_assignment) < body_statements.index(
        journey_statement
    )
    assert {
        keyword.arg for keyword in journey_call.keywords if keyword.arg is not None
    } == {
        "search_term",
        "expected_results",
        "checkout_phone",
        "expected_total",
    }
    assert all(keyword.arg is not None for keyword in journey_call.keywords)

    page_mechanics = {
        "goto",
        "click",
        "fill",
        "press",
        "press_sequentially",
        "check",
        "screenshot",
        "locator",
        "get_by_role",
        "get_by_test_id",
    }

    def call_uses_page(node):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            return False
        receiver = node.func.value
        while isinstance(receiver, ast.Attribute):
            receiver = receiver.value
        while isinstance(receiver, ast.Call) and isinstance(
            receiver.func, ast.Attribute
        ):
            receiver = receiver.func.value
            while isinstance(receiver, ast.Attribute):
                receiver = receiver.value
        return isinstance(receiver, ast.Name) and receiver.id == "page"

    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and (node.func.attr in page_mechanics or call_uses_page(node))
        for statement in body_statements
        for node in ast.walk(statement)
    )
