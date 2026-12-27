# Stage 0: Files to upright page images

## Keep from Option 1

Steps 0.1 to 0.3 are unchanged and existing code for them should be reused: walk the applicant folders, parse file names, hash files, detect the real format, mark duplicates by SHA-256, link folders to `applicants.xlsx` with rapidfuzz, and report unmatched rows and folders.

## Step 0.4: Render each page

For every page of every canonical (non-duplicate) file, produce RGB PNGs.

1. **Size by pixels, never by DPI.** For the image readers, scale so the long edge equals `image.reader_long_edge_px` (2000). For the transcriber, scale to `image.transcriber_pixels`. Several sample PDFs declare a page size of about 2,229 by 3,313 points, so rendering at 300 DPI would give roughly 9,300 by 13,800 pixels per page.
2. **Small images.** If the source long edge is under `image.small_source_px` (700), upscale the readers' copy with Lanczos and flag `low_resolution`. Upscaling adds no information. Two sample ID cards are only about 340 to 400 pixels wide.
3. **Color stays.** Do not binarize or threshold. Certificates have patterned security backgrounds that thresholding turns into noise.
4. Apply EXIF orientation. Render one page at a time. Respect `max_pages_per_file` and record truncation as an issue, never silently.

## Step 0.5: Turn the page upright

In the trials, the models read almost nothing correctly from certificates scanned sideways, and one invented a name and a university. This step therefore comes before any model.

1. Run `tesseract <image> - --psm 0`, which uses the `osd` data and detects orientation only.
2. If `Orientation confidence` is at least `orientation.tesseract_min_confidence` (1.0), turn the image **clockwise** by the `Rotate` value. Pillow's `Image.rotate` turns counterclockwise, so use `rotate(-angle, expand=True)`.
3. If the confidence is lower, or Tesseract gives no answer, leave the page as it is and flag `orientation_unsure`.

This is the only permitted use of Tesseract. It must never read text.

On the 38 trial pages, this found every sideways page, turned no upright one, and gave no answer on two. In 99 further artificial rotations, every wrong answer had a confidence below 0.6.

## Step 0.6: Keep the text layer when there is one

Some CVs and IELTS forms have stored text. Where PyMuPDF returns at least `text_layer_min_words` words, keep it as `text_layer`. The first reading then uses that text instead of the image (`01-first-reading.md`). This path was not covered by the trials.

## Output per page

`PageImage`: file id, page number, PNG paths in the cache, pixel size, source pixel size, rotation applied, orientation confidence, flags, `text_layer` (may be empty).

## Tests

- A page declared at 2,229 by 3,313 points renders at the configured sizes.
- A made-up page turned by 90, 180 and 270 degrees comes back upright. Test the pixels, not only the angle.
- Low orientation confidence and an empty Tesseract answer both leave the page unchanged and flagged.
- A test asserts that Tesseract is only ever called with `--psm 0`.
- A 344 by 226 image is upscaled and flagged; EXIF-rotated photo; mixed-case extension; corrupt file becomes `UNREADABLE` and the run continues.
