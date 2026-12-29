"""Opens a profile, looks at a page with Playwright and closes the profile again.

    pip install playwright
    python examples/playwright_example.py "Name of a profile" [https://example.com]

GhostCore has to run.  Only automate websites you are allowed to use this way."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))          # not needed when ghostcore_client.py lies next to your script
from playwright.sync_api import sync_playwright  # noqa: E402
from ghostcore_client import GhostCore, GhostCoreError  # noqa: E402


def main(who, url):
    try:
        with GhostCore().opened(who) as profile, sync_playwright() as pw:
            context = pw.chromium.connect_over_cdp(profile.address).contexts[0]             # the profile itself, with its cookies.  (new_context() would be a stranger without its proxy login)
            page = context.new_page()
            page.goto(url)
            print(page.title())
            page.close()
    except GhostCoreError as e:
        sys.exit(str(e))


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'https://example.com')
