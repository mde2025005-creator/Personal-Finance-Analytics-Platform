from __future__ import annotations

import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

import pandas as pd

from transactions import normalize_transactions, parse_amount


DATE_PATTERN = re.compile(r"\b(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{4}[-/]\d{1,2}[-/]\d{1,2})\b")
UPI_DATE_PATTERN = re.compile(r"\b([A-Z][a-z]{2}\s*\d{1,2},\s*\d{4})\b")
TRANSACTION_START_PATTERN = re.compile(r"^(Paid to|Payment to|Received from|Refund from|Paid by)\b", re.IGNORECASE)


def safe_unlink(path: str | None) -> None:
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except PermissionError:
        # Windows can keep PDF handles locked briefly after OCR/PDF parsing.
        pass


def read_pdf_text(file: str | BinaryIO) -> str:
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("PDF import requires pdfplumber. Run: pip install -r requirements.txt") from exc

    temp_path: str | None = None
    if not isinstance(file, (str, Path)):
        with NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
            temp_file.write(file.read())
            temp_path = temp_file.name
        pdf_path = temp_path
    else:
        pdf_path = str(file)

    try:
        with pdfplumber.open(pdf_path) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages]
        return "\n".join(pages)
    finally:
        safe_unlink(temp_path)


def read_pdf_tables(file: str | BinaryIO) -> list[pd.DataFrame]:
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("PDF import requires pdfplumber. Run: pip install -r requirements.txt") from exc

    temp_path: str | None = None
    if not isinstance(file, (str, Path)):
        file.seek(0)
        with NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
            temp_file.write(file.read())
            temp_path = temp_file.name
        pdf_path = temp_path
    else:
        pdf_path = str(file)

    try:
        frames = []
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables() or []:
                    if len(table) < 2:
                        continue
                    header = [str(cell or "").strip() for cell in table[0]]
                    rows = table[1:]
                    if any(header):
                        frames.append(pd.DataFrame(rows, columns=header))
        return frames
    finally:
        safe_unlink(temp_path)


def configure_tesseract() -> None:
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError("Scanned PDF import requires pytesseract. Run: pip install -r requirements.txt") from exc

    common_path = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
    if common_path.exists():
        pytesseract.pytesseract.tesseract_cmd = str(common_path)


def read_pdf_ocr_text(file: str | BinaryIO) -> str:
    try:
        import pypdfium2 as pdfium
        import pytesseract
    except ImportError as exc:
        raise RuntimeError("Scanned PDF import requires pypdfium2 and pytesseract.") from exc

    configure_tesseract()

    temp_path: str | None = None
    if not isinstance(file, (str, Path)):
        file.seek(0)
        with NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
            temp_file.write(file.read())
            temp_path = temp_file.name
        pdf_path = temp_path
    else:
        pdf_path = str(file)

    try:
        pdf = pdfium.PdfDocument(pdf_path)
        pages = []
        for page in pdf:
            image = page.render(scale=2).to_pil()
            pages.append(pytesseract.image_to_string(image, config="--psm 6"))
            page.close()
        pdf.close()
        return "\n".join(pages)
    finally:
        safe_unlink(temp_path)


def split_section(text: str, start: str, end: str | None = None) -> str:
    if start not in text:
        return ""
    section = text.split(start, 1)[1]
    if end and end in section:
        section = section.split(end, 1)[0]
    return section


def parse_upi_statement_sections(text: str) -> pd.DataFrame:
    if "Transaction Details" not in text or "Amount" not in text:
        return pd.DataFrame()

    rows = []
    for page_text in text.split("Page "):
        date_section = split_section(page_text, "Date", "Transaction Details")
        details_section = split_section(page_text, "Transaction Details", "Type")
        type_section = split_section(page_text, "Type", "Amount")
        amount_section = split_section(page_text, "Amount")

        dates = [match.group(1).replace(" ", "") for match in UPI_DATE_PATTERN.finditer(date_section)]
        types = re.findall(r"\b(DEBIT|CREDIT)\b", type_section, flags=re.IGNORECASE)

        amount_lines = []
        for line in amount_section.splitlines():
            cleaned = line.strip()
            if not cleaned or "support." in cleaned.lower() or "generated statement" in cleaned.lower():
                continue
            if re.search(r"\d", cleaned):
                amount_lines.append(cleaned)
        amounts = [parse_amount(line) for line in amount_lines]
        amounts = [amount for amount in amounts if amount > 0]

        detail_blocks = []
        current_block: list[str] = []
        for raw_line in details_section.splitlines():
            line = " ".join(raw_line.split())
            if not line:
                continue
            if TRANSACTION_START_PATTERN.match(line) and current_block:
                detail_blocks.append(current_block)
                current_block = [line]
            else:
                current_block.append(line)
        if current_block:
            detail_blocks.append(current_block)

        count = min(len(dates), len(detail_blocks), len(types), len(amounts))
        for index in range(count):
            block = detail_blocks[index]
            description = block[0]
            transaction_id = ""
            for line in block:
                if "Transaction ID" in line:
                    transaction_id = line.split("Transaction ID", 1)[1].strip()
                    break
            transaction_type = "income" if types[index].upper() == "CREDIT" else "expense"
            rows.append(
                {
                    "date": dates[index],
                    "transaction_id": transaction_id or f"{dates[index]}-{index}-{amounts[index]}",
                    "description": description,
                    "amount": amounts[index] if transaction_type == "income" else -amounts[index],
                    "type": transaction_type,
                    "payment_mode": "UPI/PDF Statement",
                }
            )

    return pd.DataFrame(rows)


def parse_upi_ocr_rows(text: str) -> pd.DataFrame:
    rows = []
    current_row: dict | None = None

    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue

        date_match = UPI_DATE_PATTERN.search(line)
        type_match = re.search(r"\b(DEBIT|CREDIT)\b", line, flags=re.IGNORECASE)
        if date_match and type_match:
            if current_row:
                rows.append(current_row)

            transaction_date = date_match.group(1)
            transaction_type = "income" if type_match.group(1).upper() == "CREDIT" else "expense"
            description = line[date_match.end() : type_match.start()].strip() or "PDF transaction"
            amount_text = line[type_match.end() :].strip()
            amount_matches = re.findall(r"(?:INR|Rs\.?|₹|%)?\s*\d[\d,]*\.?\d{0,2}", amount_text)
            amount = parse_amount(amount_matches[0]) if amount_matches else 0.0
            current_row = {
                "date": transaction_date,
                "transaction_id": "",
                "description": description,
                "amount": amount if transaction_type == "income" else -abs(amount),
                "type": transaction_type,
                "payment_mode": "UPI/PDF Statement",
            }
            continue

        if current_row and "Transaction ID" in line:
            current_row["transaction_id"] = line.split("Transaction ID", 1)[1].strip()

    if current_row:
        rows.append(current_row)

    parsed = pd.DataFrame(rows)
    if parsed.empty:
        return parsed
    parsed = parsed[parsed["amount"].abs() > 0]
    parsed["transaction_id"] = parsed.apply(
        lambda row: row["transaction_id"] or f"{row['date']}-{row.name}-{abs(row['amount'])}",
        axis=1,
    )
    return parsed


def parse_text_lines(text: str) -> pd.DataFrame:
    rows = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        date_match = DATE_PATTERN.search(line)
        if not date_match:
            continue

        amounts = re.findall(r"(?<!\w)(?:INR|Rs\.?|₹)?\s*-?\d[\d,]*\.?\d{0,2}(?!\w)", line)
        numeric_amounts = [parse_amount(amount) for amount in amounts]
        numeric_amounts = [amount for amount in numeric_amounts if amount != 0]
        if not numeric_amounts:
            continue

        transaction_date = date_match.group(1)
        amount = numeric_amounts[-1]
        description = line.replace(transaction_date, "").strip()
        for amount_text in amounts:
            description = description.replace(amount_text, "").strip()

        lowered = line.lower()
        transaction_type = "income" if any(token in lowered for token in [" cr ", " credit ", " deposit "]) else "expense"

        rows.append(
            {
                "date": transaction_date,
                "description": description or "PDF transaction",
                "amount": amount if transaction_type == "income" else -abs(amount),
                "type": transaction_type,
                "payment_mode": "PDF Statement",
            }
        )
    return pd.DataFrame(rows)


def read_transactions_pdf(file: str | BinaryIO) -> pd.DataFrame:
    table_frames = read_pdf_tables(file)
    for frame in table_frames:
        try:
            normalized = normalize_transactions(frame)
            if not normalized.empty:
                return normalized
        except Exception:
            continue

    if not isinstance(file, (str, Path)):
        file.seek(0)
    text = read_pdf_text(file)
    if not text.strip():
        if not isinstance(file, (str, Path)):
            file.seek(0)
        text = read_pdf_ocr_text(file)

    upi_parsed = parse_upi_ocr_rows(text)
    if not upi_parsed.empty:
        return normalize_transactions(upi_parsed)

    upi_parsed = parse_upi_statement_sections(text)
    if not upi_parsed.empty:
        return normalize_transactions(upi_parsed)

    parsed = parse_text_lines(text)
    if parsed.empty:
        raise ValueError("Could not detect transactions in this PDF. Try exporting CSV or use a text-based statement PDF.")
    return normalize_transactions(parsed)
