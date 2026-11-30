"""Click through the demo with the typed fallback (no microphone) using Playwright.

Usage: python e2e/ui_flow.py [base_url] [screenshot_dir]
Requires: pip install playwright && playwright install chromium. Run against a fresh database.
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "e2e/screenshots")
OUT.mkdir(parents=True, exist_ok=True)


def type_msg(page: Page, text: str, expect_text: str | None = None) -> None:
    page.get_by_test_id("type-input").fill(text)
    page.get_by_test_id("type-input").press("Enter")
    if expect_text:
        expect(page.get_by_test_id("agent-reply")).to_contain_text(expect_text, timeout=10000)


def doctor_say(page: Page, text: str, expect_text: str) -> None:
    page.get_by_test_id("doctor-input").fill(text)
    page.get_by_test_id("doctor-input").press("Enter")
    expect(page.get_by_test_id("doctor-card")).to_contain_text(expect_text, timeout=10000)


def main() -> None:
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, locale="en-IN")
        desk = ctx.new_page()
        desk.on("pageerror", lambda e: errors.append(f"desk: {e}"))
        desk.goto(BASE)
        expect(desk.get_by_text("Bed 307")).to_be_visible()
        desk.screenshot(path=OUT / "01_desk.png")

        type_msg(desk, "Create a cashless case for bed 204. Patient has acute appendicitis, doctor has recommended surgery.", "Created a cashless case for bed 204")
        type_msg(desk, "Policy number SUR HLT 2026 004512, Suraksha Insurance. Expected stay three days, estimate around eighty-five thousand.", "Suraksha Insurance (mock) format")
        desk.get_by_role("tab", name="Documents").click()
        desk.get_by_test_id("load-samples").click()
        expect(desk.get_by_test_id("agent-reply")).to_contain_text("CBC report is not attached", timeout=10000)
        desk.get_by_role("tab", name="Fields").click()
        desk.screenshot(path=OUT / "02_after_documents.png")
        type_msg(desk, "Ask the doctor.", "voice request")

        doc = ctx.new_page()
        doc.on("pageerror", lambda e: errors.append(f"doctor: {e}"))
        doc.goto(f"{BASE}/doctor")
        expect(doc.get_by_test_id("doctor-card")).to_contain_text("Bed 204")
        doc.screenshot(path=OUT / "03_doctor_incoming.png")
        doctor_say(doc, "Kal shaam se pain hai, ab right lower side mein shift ho gaya hai. Rebound tenderness hai, guarding bhi hai.", "Rebound tenderness present")
        doc.screenshot(path=OUT / "04_doctor_readback.png")
        doctor_say(doc, "Haan, sahi hai.", "Saved")
        doctor_say(doc, "Actually, two days, not since yesterday.", "2 days")
        doctor_say(doc, "yes", "Saved")
        expect(desk.get_by_text("2 days; pain migrated to right lower abdomen")).to_be_visible(timeout=10000)

        # Coordinator view updated live via SSE (no reload).
        expect(desk.get_by_text("Rebound tenderness present, guarding present")).to_be_visible(timeout=10000)
        type_msg(desk, "Is the case ready for pre-authorization?", "CBC report")
        desk.get_by_role("tab", name="Documents").click()
        desk.get_by_test_id("doc-cbc_report").get_by_role("button", name="Mark attached").click()
        expect(desk.get_by_test_id("generate")).to_be_enabled(timeout=10000)
        type_msg(desk, "Generate the pre-auth form.", "Say yes to confirm")
        type_msg(desk, "yes", "ready to download")
        expect(desk.get_by_test_id("download")).to_be_visible(timeout=10000)
        type_msg(desk, "The TPA is asking for additional clinical justification for surgery.", "rebound tenderness and guarding")
        desk.get_by_role("tab", name="TPA query").click()
        expect(desk.get_by_text("Please share CBC report and WBC count.")).to_be_visible()
        desk.screenshot(path=OUT / "05_tpa.png")
        type_msg(desk, "I approve this case", "Say yes to confirm")
        type_msg(desk, "haan", "TPA portal")
        desk.get_by_role("tab", name="Fields").click()
        desk.screenshot(path=OUT / "06_approved.png")
        desk.get_by_role("tab", name="Audit log").click()
        desk.screenshot(path=OUT / "07_audit.png")
        browser.close()
    if errors:
        print("PAGE ERRORS:", *errors, sep="\n")
        sys.exit(1)
    print(f"UI flow passed. Screenshots in {OUT}")


if __name__ == "__main__":
    main()
