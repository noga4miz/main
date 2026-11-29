# Test plan: browse, compare, and view checkout total

Written in plain language by QA. Plan2Code converts this into a Playwright
test file under `qa-team/ui-tests/generated/`.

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
