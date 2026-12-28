"""Bounded, explicit column mapping shared by preview and commit."""

import csv
import re
from io import StringIO

from .engine import require

# The order also determines dependency resolution. Optional columns come last.
SCHEMAS = {
    "accounts": ("code name kind", "book group"),
    "contacts": ("name kind", "pan contact address limit"),
    "items": ("sku name unit price stock taxable", "reorder tracking"),
    "warehouses": ("name", ""),
    "bills": ("party reference due amount", ""),
    "advances": ("party reference amount", ""),
    "stock": ("sku warehouse qty value", "lot manufactured expiry"),
    "assets": ("reference name acquired cost accumulated residual months", ""),
    "balances": ("code debit credit", ""),
}
ALIASES = {
    "code": ["ledger code", "account code", "account no"],
    "sku": ["item code", "product code", "stock code", "barcode"],
    "name": ["ledger name", "party name", "item name", "product name", "godown name", "asset name"],
    "kind": ["type", "account type", "party type", "class"],
    "contact": ["mobile", "phone", "mobile no"],
    "pan": ["pan no", "pan number", "vat no", "pan vat"],
    "limit": ["credit limit"],
    "unit": ["uom", "base units"],
    "reorder": ["reorder level"],
    "stock": ["track stock"],
    "tracking": ["stock tracking", "tracking type"],
    "lot": ["batch", "batch no", "serial", "serial number", "IMEI"],
    "manufactured": ["manufacture date", "mfg date"],
    "expiry": ["expiry date", "expiration date"],
    "taxable": ["tax treatment", "vat treatment"],
    "price": ["selling price", "sales rate", "sale price"],
    "party": ["party name", "ledger name", "customer", "supplier"],
    "reference": ["invoice no", "bill no", "ref no", "voucher no", "asset code"],
    "due": ["due date"],
    "amount": ["outstanding amount", "balance due", "outstanding", "pending amount"],
    "warehouse": ["godown", "location"],
    "qty": ["quantity", "closing qty", "opening qty"],
    "value": ["stock value", "closing value", "opening value"],
    "acquired": ["purchase date", "acquisition date"],
    "accumulated": ["accumulated depreciation"],
    "residual": ["residual value", "salvage value"],
    "months": ["remaining months"],
    "debit": ["dr", "debit balance", "debit amount", "closing debit"],
    "credit": ["cr", "credit balance", "credit amount", "closing credit"],
}
MAX_ROWS = 5000
MAX_BYTES = 1_500_000


def normalized(name):
    return re.sub(r"[\s_./()-]+", "", name.casefold())


def reader_for(content):
    require(
        isinstance(content, str) and len(content.encode()) <= MAX_BYTES,
        "Use a UTF-8 file up to 1.5 MB.",
    )
    require(not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", content), "Use plain UTF-8 CSV or TSV.")
    content = content.lstrip("\ufeff").strip("\r\n")
    first = content.partition("\n")[0]
    delimiter = "\t" if "\t" in first else ";" if ";" in first and "," not in first else ","
    reader = csv.reader(StringIO(content, newline=""), delimiter=delimiter, strict=True)
    headers = [v.strip() for v in next(reader, [])]
    require(
        1 <= len(headers) <= 60
        and all(0 < len(v) <= 100 for v in headers)
        and len({normalized(v) for v in headers}) == len(headers),
        "Use 1–60 unique, non-empty column headings.",
    )
    return headers, reader


def columns(name, headers, source=""):
    from .profiles import PROFILES

    profile = PROFILES.get(source, {})
    required, optional = SCHEMAS[name]
    mapping = {}
    for key in (required + " " + optional).split():
        options = {normalized(v) for v in [key, *ALIASES.get(key, []), *profile.get(key, [])]}
        found = [v for v in headers if normalized(v) in options]
        if not found and name == "balances" and key == "code":
            found = [
                v
                for v in headers
                if normalized(v) in ("ledgername", "accountname", "ledger", "particulars")
            ]
        if len(found) == 1:
            mapping[key] = found[0]
    return mapping


def inspect_file(data):
    name = data.get("sheet")
    require(name in SCHEMAS, "Choose an import type.")
    try:
        headers, reader = reader_for(data.get("text"))
        example = next(reader, [])
        require(len(example) == len(headers), "Check the first data row against the headings.")
        return dict(
            headers=headers,
            sample=[v[:100] for v in example],
            mapping=columns(name, headers, data.get("source", "")),
        )
    except csv.Error:
        raise ValueError("Check quotes and column separators.")


def records(files):
    require(
        isinstance(files, dict) and files and files.keys() <= SCHEMAS.keys(),
        "Choose a supported data file.",
    )
    count = size = 0
    for name, (required, optional) in SCHEMAS.items():
        if name not in files:
            continue
        file = files[name]
        require(isinstance(file, dict) and isinstance(file.get("text"), str), "Check the file.")
        size += len(file["text"].encode())
        require(size <= MAX_BYTES, "The combined files exceed 1.5 MB.")
        try:
            headers, reader = reader_for(file["text"])
            mapping = file.get("mapping", columns(name, headers))
            require(
                isinstance(mapping, dict)
                and set(required.split())
                <= mapping.keys()
                <= set((required + " " + optional).split())
                and all(h in headers for h in mapping.values())
                and len(set(mapping.values())) == len(mapping),
                f"{name} • Map each required field to a different source column.",
            )
            missing = set(headers) - set(mapping.values())
            require(
                file.get("ignore", []) == [h for h in headers if h in missing],
                f"{name} • Confirm any unused columns.",
            )
            indexes = {key: headers.index(header) for key, header in mapping.items()}
            before = count
            for values in reader:
                if not values:
                    continue
                count += 1
                require(count <= MAX_ROWS, f"Use at most {MAX_ROWS:,} data rows per import.")
                at = f"{name} • line {reader.line_num}"
                require(len(values) == len(headers), f"{at} • Incorrect column count.")
                row = {k: values[i].strip() for k, i in indexes.items()}
                require(all(len(v) <= 350 for v in row.values()), f"{at} • Field too long.")
                require(
                    not any(
                        v.startswith(("=", "+", "@")) for k, v in row.items() if k != "contact"
                    ),
                    f"{at} • Paste values only, without formulas.",
                )
                yield name, at, row
            require(count > before, f"{name} • No data rows.")
        except csv.Error:
            raise ValueError(f"{name} • Check CSV quoting and field lengths.")
