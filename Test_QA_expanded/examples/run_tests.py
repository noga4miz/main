from typing import Any, Dict

from main import start_emulators
from src.testing.test_framework import AmmeterTestFramework


def main() -> Dict[str, Dict[str, Any]]:
    framework = AmmeterTestFramework()
    start_emulators(framework.config)
    results = {}

    for ammeter_type in framework.config["ammeters"]:
        result = framework.run_test(ammeter_type)
        results[ammeter_type] = result
        sampling = result["sampling"]
        print(
            f"{ammeter_type.title()}: {result['status'].upper()} "
            f"({sampling['collected_count']} measurements)"
        )
        if result["statistics"] is not None:
            for name, value in result["statistics"].items():
                print(f"  {name.replace('_', ' ').title()}: {value:.6f} A")
        if result["error"] is not None:
            print(f"  Error: {result['error']['message']}")

    return results


if __name__ == "__main__":
    test_results = main()
    if any(result["status"] != "passed" for result in test_results.values()):
        raise SystemExit(1)
