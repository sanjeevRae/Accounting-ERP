"""Convert data-only spreadsheets and Tally contact masters to the common CSV preview."""

import base64
import csv
import re
from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO, StringIO
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .engine import require
from .import_files import MAX_BYTES, MAX_ROWS


def as_csv(rows):
    output = StringIO(newline="")
    writer = csv.writer(output)
    for n, row in enumerate(rows):
        require(n <= MAX_ROWS, "Split the file into smaller sheets.")
        writer.writerow(row)
        require(output.tell() <= MAX_BYTES, "Converted sheet exceeds 1.5 MB.")
    return output.getvalue()


def tally_contacts(content):
    try:
        root = ElementTree.fromstring(content, forbid_dtd=True)
    except (ParseError, DefusedXmlException, LookupError):
        raise ValueError("Use a plain Tally ledger XML export without DTDs or entities.")
    require(
        not any(True for _ in root.iter("VOUCHER")),
        "Export ledger masters separately from vouchers.",
    )
    rows = [["name", "kind", "contact", "address"]]
    skipped = 0
    for ledger in root.iter("LEDGER"):
        group = ledger.findtext("PARENT", "").strip().casefold()
        if group not in ("sundry debtors", "sundry creditors"):
            skipped += 1
            continue
        name = ledger.get("NAME") or ledger.findtext("NAME") or ledger.findtext(".//NAME.LIST/NAME")
        phone = ledger.findtext("LEDGERMOBILE") or ledger.findtext("LEDGERPHONE")
        address = ", ".join(
            a.text.strip() for a in ledger.findall("ADDRESS.LIST/ADDRESS") if a.text
        )
        rows.append([name, group, phone, address])
    require(len(rows) > 1, "No direct Sundry Debtors or Sundry Creditors ledgers found.")
    return dict(
        text=as_csv(rows),
        warning=(
            f"Found {len(rows) - 1} contacts. Skipped {skipped} other ledgers. "
            "Only name, contact, group and address transfer. PAN, balances, subgroups and vouchers are excluded."
        ),
    )


def excel_value(cell):
    value = cell.value
    if value is None:
        return ""
    require(
        cell.data_type not in ("f", "e", "b"),
        f"{cell.coordinate} • Paste plain values in place of formulas, errors or booleans.",
    )
    if isinstance(value, datetime):
        require(value.time() == time.min, f"{cell.coordinate} • Use a date without time.")
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        require(
            "%" not in cell.number_format and not re.fullmatch(r"0{2,}", cell.number_format),
            f"{cell.coordinate} • Convert percentages and padded identifiers to plain text.",
        )
        return format(Decimal(str(value)), "f")
    require(isinstance(value, str), f"{cell.coordinate} • Use plain text or numbers.")
    return value


def excel_rows(sheet):
    sheet.reset_dimensions()
    width = None
    for index, row in enumerate(sheet.rows, 1):
        require(
            index <= MAX_ROWS + 1 and len(row) <= 60, "Use up to 60 columns and 5,000 data rows."
        )
        cells = [excel_value(c) for c in row]
        while cells and cells[-1] == "":
            cells.pop()
        if index == 1:
            width = len(cells)
            require(width, "Start row 1 with column headings.")
        require(len(cells) <= width, f"Row {index} extends beyond the headings.")
        yield cells + [""] * (width - len(cells)) if cells else []


def workbook(content):
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        with ZipFile(BytesIO(content)) as archive:
            files = archive.infolist()
            require(
                len(files) <= 100
                and len({f.filename for f in files}) == len(files)
                and sum(f.file_size for f in files) <= 8_000_000
                and all(
                    f.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                    and not f.flag_bits & 1
                    and not f.filename.lower().endswith(".bin")
                    for f in files
                ),
                "Use a small unencrypted XLSX without macros.",
            )
            # Validate sparse indexes before the spreadsheet reader expands gaps.
            for f in files:
                if f.filename.startswith("xl/worksheets/") and f.filename.endswith(".xml"):
                    with archive.open(f) as stream:
                        for _, node in ElementTree.iterparse(stream, forbid_dtd=True):
                            if node.tag.endswith("}row"):
                                require(
                                    int(node.get("r", "1")) <= MAX_ROWS + 1
                                    and node.get("hidden") not in ("1", "true"),
                                    "Use at most 5,000 visible rows. Remove hidden rows.",
                                )
                            elif node.tag.endswith("}c"):
                                require(
                                    re.fullmatch(
                                        r"(?:[A-Z]|A[A-Z]|B[A-H])[1-9][0-9]{0,3}", node.get("r", "")
                                    ),
                                    "Use at most 60 spreadsheet columns.",
                                )
                            node.clear()
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            require(
                len(book.sheetnames) == len(book.worksheets) == 1 and book.active is not None,
                "Save just one visible worksheet in each XLSX file.",
            )
            return dict(
                text=as_csv(excel_rows(book.active)),
                warning=(
                    "Check numeric IDs and leading zeros. Use text for codes and references. All columns are read."
                ),
            )
        finally:
            book.close()
    except (
        BadZipFile,
        InvalidFileException,
        KeyError,
        IndexError,
        TypeError,
        ParseError,
        DefusedXmlException,
        OSError,
        RuntimeError,
        EOFError,
        OverflowError,
        AttributeError,
    ):
        raise ValueError("Cannot read this workbook. Save a values-only XLSX or UTF-8 CSV.")


def convert(data):
    raw = data.get("encoded")
    require(isinstance(raw, str) and len(raw) <= MAX_BYTES * 4 // 3, "Use a file up to 1.5 MB.")
    content = base64.b64decode(raw, validate=True)
    if data.get("format") == "xlsx":
        return workbook(content)
    require(
        data.get("format") == "xml" and data.get("sheet") == "contacts",
        "XML is supported for Tally contacts only.",
    )
    return tally_contacts(content)
