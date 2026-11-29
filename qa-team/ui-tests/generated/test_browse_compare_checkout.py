"""
Generated from: qa-team/ui-tests/test-plans/browse_compare_checkout.md
"""

from ui_automation import UiAutomation


def test_browse_compare_and_view_checkout_total(page, base_url, ui_run_dir, ui_browser_config):
    automation = UiAutomation(page, base_url, ui_run_dir, browser_config=ui_browser_config)
    automation.browse_compare_checkout(
        search_term='Aster',
        expected_results=(('phone-card-aster-p1', 'Aster P1', '$499'), ('phone-card-aster-p1-pro', 'Aster P1 Pro', '$799')),
        checkout_phone='Aster P1',
        expected_total='$499',
    )
