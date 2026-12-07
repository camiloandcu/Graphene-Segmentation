"""Check the browser screening flow against a local server with a selected model."""

import argparse
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("images", type=Path, nargs=3, help="Three authorized PNG or JPEG inputs")
parser.add_argument("--url", default="http://127.0.0.1:8000")
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--browser-executable")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)


def download(page, control):
    with page.expect_download() as saved:
        control.click()
    return Path(saved.value.path()).read_bytes()


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=args.browser_executable)
    page = browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    upload = page.locator("#screening-files")
    analyze = page.get_by_role("button", name="Find few-layer graphene")
    page.goto(args.url + "/#workspace")
    expect(page.get_by_role("heading", name="Analyze images", exact=True)).to_be_visible()
    page.get_by_role("status").filter(has_text="Connected locally").wait_for()
    page.wait_for_function("document.querySelector('.intake-model').innerText.includes('Change model')")
    page.screenshot(path=args.output / "analyze-desktop.png", full_page=True)
    with page.expect_file_chooser() as picker:
        page.get_by_role("button", name="Choose images").click()
    picker.value.set_files(str(args.images[0]))
    analyze.click()
    expect(page.get_by_role("status").filter(has_text="1 of 1 images analyzed")).to_be_visible(timeout=90000)
    expect(page.get_by_role("heading", name=args.images[0].name, exact=True)).to_be_visible()
    page.get_by_role("link", name="Analyze images").click()
    page.get_by_role("button", name="Start new batch").click()
    page.get_by_role("dialog").get_by_role("button", name="Start new batch").click()
    upload.set_input_files(str(args.images[0]))
    upload.set_input_files([str(file) for file in args.images[1:]])
    page.get_by_role("button", name=f"Remove {args.images[1].name}", exact=True).click()
    expect(page.get_by_text("2 images", exact=True)).to_be_visible()
    upload.set_input_files(str(args.images[1]))
    upload.set_input_files({"name": "broken.jpg", "mimeType": "image/jpeg", "buffer": b"invalid JPEG"})
    expect(page.get_by_text("4 images", exact=True)).to_be_visible()
    analyze.click()
    expect(page.get_by_role("progressbar")).to_be_visible()
    expect(page.get_by_role("heading", name="Review results", exact=True)).to_be_focused(timeout=90000)
    expect(page.get_by_role("status").filter(has_text="3 of 4 images analyzed")).to_contain_text("1 failed")
    page.get_by_text("1 image needs attention", exact=True).click()
    expect(page.get_by_text("Choose a readable PNG or JPEG image.")).to_be_visible()
    with page.expect_response(lambda response: "filename=broken.jpg" in response.url) as retried:
        page.get_by_role("button", name="Retry failed images").click()
    assert retried.value.status == 422
    expect(page.get_by_role("button", name="Retry failed images")).to_be_enabled()
    page.get_by_text("1 image needs attention", exact=True).click()

    ranking = csv.DictReader(io.StringIO(download(page, page.get_by_role("button", name="Ranking CSV")).decode()))
    rows = list(ranking)
    fractions = [float(row["few_layer_fraction"]) for row in rows]
    assert fractions == sorted(fractions, reverse=True)
    assert len(rows) == len({row["result_id"] for row in rows}) == 3
    with ZipFile(io.BytesIO(download(page, page.get_by_role("button", name="Masks ZIP")))) as masks:
        saved_rows = json.loads(masks.read("ranking.json"))
        assert [row["result_id"] for row in rows] == [row["result_id"] for row in saved_rows]
        assert len({row["model_id"] for row in rows}) == 1
        for row in saved_rows:
            mask_url = f"{args.url}/api/screening/results/{row['result_id']}/mask.png"
            assert page.request.get(mask_url).body() == masks.read(row["mask"])

    viewport = page.get_by_role("region", name="Scrollable microscopy images")
    expect(viewport.get_by_role("img").first).to_be_visible()
    page.wait_for_function("Array.from(document.querySelectorAll('.microscope-image img')).every(img => img.complete && img.naturalWidth > 0)")
    assert viewport.evaluate("(el) => el.clientHeight >= el.scrollHeight && el.clientWidth >= el.scrollWidth")
    assert viewport.locator(".microscope-image").evaluate_all("(images) => Math.abs(images[0].clientWidth - images[1].clientWidth) <= 1")
    page.screenshot(path=args.output / "results-desktop.png", full_page=True)
    page.get_by_role("button", name="Overlay", exact=True).click()
    page.get_by_label("Overlay opacity").fill("35")
    page.get_by_label("Zoom").select_option("150")
    page.get_by_role("button", name=rows[-1]["image"], exact=False).click()
    expect(page.get_by_role("heading", name=rows[-1]["image"], exact=True)).to_be_visible()
    expect(page.get_by_label("Overlay opacity")).to_have_value("35")
    expect(page.get_by_label("Zoom")).to_have_value("150")
    page.get_by_role("button", name="Mask", exact=True).click()
    expect(viewport.get_by_role("img", name=f"Segmentation mask of {rows[-1]['image']}")).to_be_visible()
    mask = download(page, page.get_by_role("link", name="Mask PNG"))
    with ZipFile(io.BytesIO(download(page, page.get_by_role("link", name="Image result ZIP")))) as result:
        assert result.read("mask.png") == mask
        assert result.read("overlay.png") == download(page, page.get_by_role("link", name="Overlay PNG"))
    page.get_by_role("link", name="Analysis settings").click()
    expect(page.get_by_role("heading", name="Segmentation models")).to_be_visible()
    page.go_back()
    expect(page.get_by_role("heading", name=rows[-1]["image"], exact=True)).to_be_visible()

    for width in (320, 390, 768, 900, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        if width == 390:
            page.get_by_role("link", name="Analysis settings").click()
            page.go_back()
            expect(page.get_by_role("button", name="Overlay", exact=True)).to_have_attribute("aria-pressed", "true")
            page.wait_for_function("Array.from(document.querySelectorAll('.microscope-image img')).every(img => img.complete && img.naturalWidth > 0)")
            page.screenshot(path=args.output / "results-phone.png", full_page=True)
    page.get_by_role("link", name="Analyze images").click()
    page.get_by_role("button", name="Start new batch").click()
    expect(page.get_by_role("dialog", name="Start a new batch?")).to_be_visible()
    expect(page.get_by_role("button", name="Keep current batch")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).not_to_be_visible()
    expect(page.get_by_text("4 images", exact=True)).to_be_visible()
    page.get_by_role("button", name="Start new batch").click()
    page.get_by_role("dialog").get_by_role("button", name="Start new batch").click()
    expect(page.get_by_role("button", name="Choose images")).to_be_focused()
    expect(page.get_by_text("0 images", exact=True)).to_be_visible()
    assert not errors, errors
    browser.close()

print("Passed image intake, real batch inference, comparison, exports, partial recovery and navigation.")
