"""Browse, compare, and checkout journey, implemented with shared UI helpers."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

import allure
from playwright.sync_api import Locator, Page, expect


PHONE_LIST_PATH = "/pages/phones-list/index.html"
COMPARE_PATH = "/pages/compare/index.html"
DETAILS_PATH = "/pages/phone-details/index.html"
CHECKOUT_PATH = "/pages/checkout/index.html"


class UiAutomation:
    """Small Playwright action layer with consistent logs, steps, and artifacts."""

    def __init__(
        self,
        page: Page,
        base_url: str,
        run_dir: Path,
        *,
        logger: logging.Logger | None = None,
        browser_config: dict[str, Any] | None = None,
    ) -> None:
        self.page = page
        self.base_url = base_url.rstrip("/")
        self.run_dir = run_dir
        self.logger = logger or logging.getLogger("qa.ui")
        self._record(
            "Browser configuration",
            expected="Configured pytest-playwright browser session",
            actual={
                **(browser_config or {}),
                "base_url": self.base_url,
                "run_dir": str(run_dir),
            },
            outcome="INFO",
        )

    def _record(
        self, action: str, *, expected: Any, actual: Any, outcome: str
    ) -> None:
        self.logger.info(
            "UI_ACTION %s",
            json.dumps(
                {
                    "action": action,
                    "expected": expected,
                    "actual": actual,
                    "outcome": outcome,
                },
                sort_keys=True,
            ),
        )

    def _perform(
        self,
        action: str,
        expected: Any,
        callback: Callable[[], Any],
        *,
        actual: Any = "completed",
    ) -> Any:
        with allure.step(action):
            try:
                result = callback()
            except Exception as error:
                self._record(
                    action,
                    expected=expected,
                    actual=f"{type(error).__name__}: {error}",
                    outcome="FAIL",
                )
                raise
            self._record(action, expected=expected, actual=actual, outcome="PASS")
            return result

    def _verify(
        self, action: str, expected: Any, assertion: Callable[[], None]
    ) -> None:
        with allure.step(action):
            try:
                assertion()
            except AssertionError as error:
                self._record(
                    action,
                    expected=expected,
                    actual=f"Playwright assertion failed: {error}",
                    outcome="FAIL",
                )
                raise
            self._record(
                action,
                expected=expected,
                actual="expectation met",
                outcome="PASS",
            )

    def open(self, path: str, description: str) -> None:
        if not self.base_url:
            raise AssertionError(
                "Application base URL is required; pass "
                "--base-url http://127.0.0.1:8080 to pytest."
            )
        self._perform(
            f"Open {description}",
            f"{self.base_url}{path}",
            lambda: self.page.goto(f"{self.base_url}{path}"),
        )
        self.verify_url(path, description)

    def click(self, locator: Locator, description: str) -> None:
        self._perform(
            f"Click {description}",
            "clicked",
            locator.click,
            actual="click completed",
        )

    def fill(self, locator: Locator, value: str, description: str) -> None:
        self._perform(
            f"Fill {description} with {value!r}",
            value,
            lambda: locator.fill(value),
            actual=value,
        )

    def type_text(self, locator: Locator, value: str, description: str) -> None:
        self._perform(
            f"Type {value!r} into {description}",
            value,
            lambda: locator.press_sequentially(value),
            actual=value,
        )

    def press(self, locator: Locator, key: str, description: str) -> None:
        self._perform(
            f"Press {key} in {description}",
            key,
            lambda: locator.press(key),
            actual=key,
        )

    def check(self, locator: Locator, description: str) -> None:
        self._perform(
            f"Select {description}",
            "checked",
            locator.check,
            actual="checked",
        )

    def verify_visible(self, locator: Locator, description: str) -> None:
        self._verify(
            f"Verify {description} is visible",
            "visible",
            lambda: expect(locator).to_be_visible(),
        )

    def verify_count(
        self, locator: Locator, count: int, description: str
    ) -> None:
        self._verify(
            f"Verify {description} count",
            count,
            lambda: expect(locator).to_have_count(count),
        )

    def verify_text(
        self, locator: Locator, text: str, description: str, *, exact: bool = False
    ) -> None:
        assertion = (
            (lambda: expect(locator).to_have_text(text))
            if exact
            else (lambda: expect(locator).to_contain_text(text))
        )
        self._verify(f"Verify {description} text", text, assertion)

    def verify_checked(self, locator: Locator, description: str) -> None:
        self._verify(
            f"Verify {description} is selected",
            True,
            lambda: expect(locator).to_be_checked(),
        )

    def verify_url(self, path: str, description: str) -> None:
        expected_path = re.compile(re.escape(path) + r"(?:\?.*)?$")
        self._verify(
            f"Verify {description} URL",
            path,
            lambda: expect(self.page).to_have_url(expected_path),
        )

    def capture(self, name: str) -> None:
        screenshot_dir = self.run_dir / "screenshots"
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = screenshot_dir / f"{name}.png"

        def save_and_attach() -> None:
            self.page.screenshot(
                path=str(screenshot_path),
                full_page=True,
                animations="disabled",
            )
            allure.attach.file(
                str(screenshot_path),
                name=name.replace("-", " ").title(),
                attachment_type=allure.attachment_type.PNG,
            )

        self._perform(
            "Capture journey screenshot",
            f"PNG saved and attached: {screenshot_path}",
            save_and_attach,
            actual=str(screenshot_path),
        )

    def verify_card(self, test_id: str, name: str, price: str) -> Locator:
        card = self.page.get_by_test_id(test_id)
        self.verify_visible(card, f"{name} card")
        self.verify_text(card, name, f"{name} card")
        self.verify_text(card, price, f"{name} price")
        return card

    def browse_compare_checkout(
        self,
        *,
        search_term: str,
        expected_results: tuple[tuple[str, str, str], ...],
        checkout_phone: str,
        expected_total: str,
    ) -> None:
        journey_data = {
            "search_term": search_term,
            "expected_search_results": expected_results,
            "checkout_phone": checkout_phone,
            "expected_checkout_total": expected_total,
        }
        allure.attach(
            json.dumps(journey_data, indent=2, sort_keys=True),
            name="Journey data and expected values",
            attachment_type=allure.attachment_type.JSON,
        )

        with allure.step("1. Search and verify the phone catalog"):
            self.open(PHONE_LIST_PATH, "phone catalog")
            self.verify_visible(
                self.page.get_by_role("heading", name="All phones", exact=True),
                "All phones heading",
            )
            self.fill(
                self.page.get_by_test_id("phone-search"),
                search_term,
                "phone search field",
            )
            cards = self.page.locator('[data-testid^="phone-card-"]')
            self.verify_count(cards, len(expected_results), "search result cards")
            products = [
                self.verify_card(test_id, name, price)
                for test_id, name, price in expected_results
            ]
            self.capture("01-aster-search-results")

        with allure.step("2. Select both phones and compare them"):
            for card, (_, name, _) in zip(products, expected_results):
                checkbox = card.locator(".compare-checkbox")
                self.verify_visible(checkbox, f"{name} compare checkbox")
                self.check(checkbox, f"{name} compare checkbox")
                self.verify_checked(checkbox, f"{name} compare checkbox")
            compare_link = self.page.get_by_role(
                "link", name=f"Compare selected ({len(products)})", exact=True
            )
            self.verify_visible(compare_link, "Compare selected link")
            self.click(compare_link, "Compare selected link")
            self.verify_url(COMPARE_PATH, "comparison page")
            comparison = self.page.get_by_test_id("compare-table")
            self.verify_visible(comparison, "comparison table")
            for _, name, price in expected_results:
                self.verify_text(comparison, name, "comparison table")
                self.verify_text(comparison, price, "comparison table")
            self.capture("02-phone-comparison")

        with allure.step("3. Open phone details and add it to checkout"):
            self.open(PHONE_LIST_PATH, "phone catalog")
            phone_id = next(
                test_id
                for test_id, name, _ in expected_results
                if name == checkout_phone
            )
            card = self.page.get_by_test_id(phone_id)
            self.verify_visible(card, f"{checkout_phone} card")
            details_link = card.get_by_role("link", name="View details", exact=True)
            self.verify_visible(details_link, f"{checkout_phone} details link")
            self.click(details_link, f"{checkout_phone} details link")
            self.verify_url(DETAILS_PATH, f"{checkout_phone} details")
            self.verify_visible(
                self.page.get_by_role("heading", name=checkout_phone, exact=True),
                f"{checkout_phone} details heading",
            )
            self.capture("03-aster-p1-details")
            add_to_cart = self.page.get_by_test_id("add-to-cart")
            self.verify_visible(add_to_cart, "Add to cart control")
            self.click(add_to_cart, "Add to cart control")
            self.verify_url(CHECKOUT_PATH, "checkout page")

        with allure.step("4. Verify the checkout phone and total"):
            checkout_box = self.page.get_by_test_id("checkout-box")
            self.verify_visible(checkout_box, "checkout box")
            self.verify_text(checkout_box, checkout_phone, "checkout box")
            checkout_total = self.page.get_by_test_id("checkout-total")
            self.verify_visible(checkout_total, "checkout total")
            self.verify_text(
                checkout_total, expected_total, "checkout total", exact=True
            )
            self.capture("04-aster-p1-checkout")
