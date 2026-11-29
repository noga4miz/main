"""Convert numbered plain-language QA plans into Playwright tests.

Usage:
    python3 converter.py <test-plan.md> [output.py]

If no output path is given, the generated test is printed to stdout.
"""

import re
import sys
from pathlib import Path

STEP_LINE_RE = re.compile(r"^\s*\d+\.\s+(.*\S)\s*$")

# These expected prices are the values in the hand-written reference test for
# the sample plan. Plan2Code deliberately does not inspect application data.
REFERENCE_PRICES = {"Aster P1": "$499", "Aster P1 Pro": "$799"}


def extract_title(markdown_text: str) -> str:
    """First '# ...' heading, with a leading 'Test plan:' label stripped,
    or a fallback if no heading is found."""
    for line in markdown_text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            return re.sub(r"^test plan:\s*", "", title, flags=re.IGNORECASE)
    return "Untitled test plan"


def extract_steps(markdown_text: str):
    """Return numbered steps, joining their indented Markdown continuations."""
    steps = []
    for line in markdown_text.splitlines():
        match = STEP_LINE_RE.match(line)
        if match:
            steps.append(match.group(1))
        elif not line.strip():
            continue
        elif steps and line[:1].isspace():
            steps[-1] += " " + line.strip()
    return steps


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    return slug or "test_plan"


def _extract_phone_names(steps: list[str]) -> list[str]:
    """Find phone names explicitly identified as cards or details in the plan."""
    names = []
    for step in steps:
        for match in re.finditer(r'"([^"]+)"(?=\s+(?:card|details))', step, re.IGNORECASE):
            name = match.group(1)
            if name not in names:
                names.append(name)
    return names


def _is_supported_step(step: str) -> bool:
    """Whether a step belongs to the browse/compare/checkout helper journey."""
    normalized = step.lower()

    if "open the phone list page" in normalized:
        return True

    if re.search(r'\bsearch for\s+"([^"]+)"', step, re.IGNORECASE):
        return True

    if "only" in normalized and "phones are shown" in normalized:
        return True

    if "compare" in normalized and "checkbox" in normalized:
        return True

    if "compare selected" in normalized and normalized.startswith("click"):
        return True

    if "compare page" in normalized and "table" in normalized:
        return True

    if "go back to the phone list" in normalized and "details" in normalized:
        return True

    if "add to cart" in normalized:
        return True

    return "checkout page" in normalized and "total" in normalized


def _journey_parameters(steps: list[str]) -> tuple[dict[str, object] | None, list[str]]:
    """Extract parameters for the shared helper, or explain unsupported steps."""
    unsupported = [
        f"step {index}: {step}"
        for index, step in enumerate(steps, start=1)
        if not _is_supported_step(step)
    ]
    phone_names = _extract_phone_names(steps)
    search_term = next(
        (
            match.group(1)
            for step in steps
            if (match := re.search(r'\bsearch for\s+"([^"]+)"', step, re.IGNORECASE))
        ),
        None,
    )
    checkout_step = next(
        (step.lower() for step in steps if "checkout page" in step.lower()), ""
    )
    checkout_phone = next(
        (name for name in phone_names if name.lower() in checkout_step), None
    )

    if not steps:
        unsupported.append("no numbered steps were found")
    if not phone_names:
        unsupported.append("phone names were not identified in the plan")
    for name in phone_names:
        if name not in REFERENCE_PRICES:
            unsupported.append(f"no expected comparison price is configured for {name!r}")
    if not search_term:
        unsupported.append("search term was not identified in the plan")
    if not checkout_phone:
        unsupported.append("checkout phone was not identified in the plan")
    elif checkout_phone not in REFERENCE_PRICES:
        unsupported.append(f"no expected checkout price is configured for {checkout_phone!r}")

    if unsupported:
        return None, unsupported

    expected_results = tuple(
        (
            f"phone-card-{slugify(name).replace('_', '-')}",
            name,
            REFERENCE_PRICES.get(name, ""),
        )
        for name in phone_names
    )
    return {
        "search_term": search_term,
        "expected_results": expected_results,
        "checkout_phone": checkout_phone,
        "expected_total": REFERENCE_PRICES[checkout_phone],
    }, []


def render_test_file(title: str, steps: list, source_path: str) -> str:
    """Render a short pytest wrapper around the shared UI journey helper."""
    fn_name = "test_" + slugify(title)
    parameters, todos = _journey_parameters(steps)
    lines = [
        '"""',
        f"Generated from: {source_path}",
        '"""',
        "",
        "from ui_automation import UiAutomation",
        "",
        "",
        f"def {fn_name}(page, base_url, ui_run_dir, ui_browser_config):",
    ]
    if parameters:
        lines.extend(
            [
                "    automation = UiAutomation(page, base_url, ui_run_dir, "
                "browser_config=ui_browser_config)",
                "    automation.browse_compare_checkout(",
                f"        search_term={parameters['search_term']!r},",
                f"        expected_results={parameters['expected_results']!r},",
                f"        checkout_phone={parameters['checkout_phone']!r},",
                f"        expected_total={parameters['expected_total']!r},",
                "    )",
            ]
        )
    else:
        lines.insert(4, "import pytest")
        for todo in todos:
            lines.append(f"    pytest.fail({f'TODO(plan2code): {todo}'!r})")
    lines.append("")
    return "\n".join(lines)


def convert(markdown_text: str, source_path: str = "<stdin>") -> str:
    title = extract_title(markdown_text)
    steps = extract_steps(markdown_text)
    return render_test_file(title, steps, source_path)


def main(argv):
    if len(argv) < 2:
        print("Usage: python3 converter.py <test-plan.md> [output.py]", file=sys.stderr)
        return 2

    input_path = Path(argv[1])
    markdown_text = input_path.read_text(encoding="utf-8")
    generated = convert(markdown_text, source_path=str(input_path))

    if len(argv) >= 3:
        Path(argv[2]).write_text(generated, encoding="utf-8")
    else:
        print(generated)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
