# Stage 2: Second reading, blind

`second_reader` reads the image of **every** page, with `read_image.md` and the same schema as the first reading.

- It never sees the first reading, the transcription, the document type found by the first reader, the upload slot, or the file name.
- It reads the image even when the page has a text layer or took the Arabic route.
- It runs on pages where the first reading found nothing or failed. This is how omissions are caught.

A question such as "is the birth date 07/03/1999?" invites agreement and must never be used.

## Output

A `PageReading` with role `second`.

## Tests

- The body of the request contains no value from the first reading and no file name. Assert on the request itself.
- Every canonical page has a second reading or a recorded failure.
