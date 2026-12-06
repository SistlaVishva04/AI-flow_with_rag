"""Standalone bounded PDF extractor. Exit 2 means invalid input, 3 means a limit."""
import sys
from pathlib import Path

MAX_PAGES = 100
MAX_CHARACTERS = 250_000
MAX_FILE_BYTES = 10 * 1024 * 1024


def extract(destination):
    if sys.platform.startswith("linux"):
        import resource
        memory = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (10, 11))

    import pymupdf

    data = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        return 3
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or pdf.is_repaired or not pdf.page_count:
                return 2
            if pdf.page_count > MAX_PAGES:
                return 3
            total = 0
            with destination.open("w", encoding="utf-8", newline="") as output:
                for page in pdf:
                    text = page.get_text()
                    total += len(text)
                    if total > MAX_CHARACTERS:
                        return 3
                    output.write(text)
    except (pymupdf.FileDataError, pymupdf.EmptyFileError):
        return 2
    except MemoryError:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(extract(Path(sys.argv[1])))
